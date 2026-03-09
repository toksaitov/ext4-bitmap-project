COM 274, Linux Kernel Internals: Data Structures for Open Computing
===================================================================
# Project #2: Death by Fragmentation

## General Information

In this project, you will replace the in-memory buddy bitmap that ext4's multiblock allocator (mballoc) uses to track free disk blocks with a sorted linked list of free block ranges, hidden behind a kernel configuration option. When enabled, every allocation that was an _O(1)_ bit test becomes an _O(n)_ list traversal. The on-disk bitmap remains untouched, so the filesystem passes `e2fsck` and is mountable by stock kernels. You will then benchmark both kernels under a fragmentation-heavy workload and produce evidence of the performance difference.

## Steps

### Part 1: Setup

1. Connect to the course server using SSH.

        ssh auca

2. Clone your project repository from GitHub if you have not done so already.

        git clone <your-repository-url>
        cd project-2-*

    When Git asks for your username, enter your GitHub username or the email address associated with your GitHub account. When it asks for your password, do not enter your GitHub password. Instead, use a personal access token (classic) generated from your GitHub account settings. See [this guide](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens) for instructions on how to create one.

3. Set your name and e-mail address in Git if you have not done so.

        git config --global user.name "First Last Name"
        git config --global user.email "email@example.com"

    You can set any name and email you like, but we strongly recommend using your university email address and your first and last name so that your commits are easy to identify.

4. Create a fresh copy of the kernel source tree from the clean sources at `/usr/local/src/linux-6.8.0-94`. If you have a `~/linux-6.8.0-94` directory from a previous project, you will need to remove it first. Doing so will delete your files from the previous project, so make sure you have finished working on it and submitted all deliverables to GitHub before proceeding.

        rm -rf ~/linux-6.8.0-94
        cp -r /usr/local/src/linux-6.8.0-94 ~/linux-6.8.0-94
        cd ~/linux-6.8.0-94

5. Initialize a Git repository inside your kernel copy so you can track your changes and generate patches later.

        git init
        git add -A
        git commit -m "Initial commit"

### Part 2: Study the Existing Code

Before writing any code, examine how ext4 manages free disk blocks. The multiblock allocator (mballoc) is a complex subsystem, but you only need to understand a handful of its ~70 functions. This section maps out the ones that matter.

6. Open `fs/ext4/ext4.h` and find `struct ext4_group_info`. This structure holds per-block-group metadata used by the allocator.

        vim fs/ext4/ext4.h

    Use the Elixir cross-reference at <https://elixir.bootlin.com/linux/v6.8/source/fs/ext4/ext4.h> to navigate more easily. Key fields to notice:

    * `bb_state`: a bitfield that tracks whether the group's buddy info needs initialization.
    * `bb_free`: total number of free blocks (clusters) in this group.
    * `bb_fragments`: the number of separate free regions.
    * `bb_first_free`: the first free block in this group.
    * `bb_counters[]`: a flexible array of counters for each buddy order. `bb_counters[k]` is the number of free regions of size 2^k blocks. This is the "buddy bitmap" in summary form.

7. Open `fs/ext4/mballoc.h` and find `struct ext4_buddy`. This structure holds pointers to the buddy bitmap pages loaded into memory for a particular block group.

        vim fs/ext4/mballoc.h

    Notice `bd_buddy` (pointer to the buddy bitmap data) and `bd_bitmap` (pointer to the block bitmap data). These are the in-memory copies of the bitmaps. When the allocator needs to find free space, it reads these bitmaps.

    Also notice `struct ext4_free_extent` (already defined in this file). This structure is used by the allocation context to describe a candidate free extent (`fe_start`, `fe_len`, `fe_group`). It is *not* the sabotage structure you will create, your `struct ext4_free_block_range` is a linked-list node, while this one is a plain value.

8. Open `fs/ext4/mballoc.c` and find the `ext4_mb_generate_buddy()` function.

        vim fs/ext4/mballoc.c

    This function builds the in-memory buddy bitmap from the on-disk block bitmap. It scans the bitmap for runs of free blocks using `mb_find_next_zero_bit` and `mb_find_next_bit`, counting fragments and free blocks. The result is stored in the buddy pages and the `bb_counters[]` array.

    This is where we will add code to build the free block range list from the same bitmap scan.

9. In the same file, find the `mb_find_extent()` function. This is the core function that, given a starting block number, finds the contiguous free extent at that position using the buddy bitmap. It walks up buddy orders to determine the full extent.

    This is an _O(log n)_ operation because the buddy bitmap is hierarchical. Our replacement, walking a linked list, is _O(n)_.

10. Find the `ext4_mb_find_by_goal()` function. When the allocator has a preferred block number (a "goal"), this function loads the buddy info for that block group and calls `mb_find_extent()` to check if there is free space at the goal position.

    With the bitmap, jumping to the goal position is _O(1)_ (a direct bit test). With our linked list, finding the nearest free extent to the goal requires walking the entire list.

11. Find the `ext4_mb_mark_diskspace_used()` function. After the allocator selects blocks, this function marks them as used in the on-disk bitmap via `ext4_mb_mark_context()`. It also updates quota counters and percpu free-cluster counters.

    We will add code here to also update the free block range list (removing blocks from it, possibly splitting an extent).

12. Find the `mb_free_blocks()` function. This function is called when blocks are freed. It clears bits in the buddy bitmap, updates `bb_free`, `bb_fragments`, and the buddy counters. It also handles corruption detection (double-free).

    We will add code here to also update the free block range list (inserting a new free range, possibly merging with neighbors).

13. Find the `ext4_mb_new_blocks()` function. This is the main entry point for block allocation. Near the top, notice the line:

        if (!ext4_mb_use_preallocated(ac)) {

    This checks the preallocation system first. If preallocated blocks are available, the allocation is served immediately without touching the buddy bitmap at all. When no preallocation is available, the regular allocator runs, and that is where our linked-list replacement (`mb_find_extent`) is called. The preallocation system coexists with our changes because the underlying allocation path still goes through our modified code.

14. Understand why replacing the buddy bitmap with a linked list degrades performance. The bitmap provides:

    * _O(1)_ point query: is block X free? A single bit test.
    * _O(1)_ goal-directed lookup: jump directly to any position.
    * Fixed memory: 4 KB for 32,768 blocks, regardless of fragmentation.
    * Cache-friendly access: 512 blocks per cache line, sequential scanning.

    The linked list destroys all of these properties:

    * _O(n)_ point query: walk the list comparing ranges.
    * _O(n)_ goal-directed lookup: walk and compute distances.
    * Variable memory: each free extent is a 16-byte+ node. Under fragmentation, thousands of nodes exceed the 4 KB bitmap.
    * Cache-hostile access: list nodes are scattered in slab memory, each pointer chase is a cache miss.

### Part 3: Copy the Free Block Range Header

15. The header file is provided in your repository at `kernel/ext4_free_block_range.h`. It contains the `struct ext4_free_block_range` definition, two inline helpers, and function declarations. Copy it into the kernel source tree:

        cp ~/project-2-*/kernel/ext4_free_block_range.h ~/linux-6.8.0-94/fs/ext4/ext4_free_block_range.h

    Open the file and study its contents:

        vim ~/linux-6.8.0-94/fs/ext4/ext4_free_block_range.h

    The two inline helpers are already implemented:

    * `ext4_fbr_alloc()`: allocates a new `struct ext4_free_block_range` node using `kmalloc(sizeof(*fbr), GFP_ATOMIC)`, initializes its `list`, `start`, and `len` fields, and returns the pointer (or `NULL` on failure). We use `GFP_ATOMIC` because this function is called under a spinlock (the per-group lock), where sleeping allocations like `GFP_NOFS` would deadlock.
    * `ext4_fbr_free()`: removes a node from its list (`list_del`) and frees the memory (`kfree`).

    Below these inlines are declarations for the functions you will implement and the functions already provided in `ext4_free_block_range.c` (next step).

### Part 4: Complete the Free Block Range Implementation

16. The source file is provided in your repository at `kernel/ext4_free_block_range.c`. It contains three functions already implemented and three functions you need to complete. Copy it into the kernel source tree:

        cp ~/project-2-*/kernel/ext4_free_block_range.c ~/linux-6.8.0-94/fs/ext4/ext4_free_block_range.c

    Open the file and fill in the three function bodies marked with `TODO` comments:

        vim ~/linux-6.8.0-94/fs/ext4/ext4_free_block_range.c

    The following three functions are already implemented for you. Study them to understand the patterns used by the rest of the API:

    * `ext4_fbr_destroy(head, count)`: walks the list with `list_for_each_entry_safe()`, removes each node with `list_del()`, and frees it with `kfree()`. Resets `*count` to zero.

    * `ext4_fbr_find_by_goal(head, goal, len)`: walks the sorted list looking for an extent that contains the goal block. If found, returns it immediately. Otherwise, tracks the nearest extent with at least `len` free blocks. If nothing has enough, returns the largest extent. Returns `NULL` if the list is empty. This is _O(n)_, versus the bitmap's _O(1)_ jump-to-position.

    * `ext4_fbr_is_free(head, block)`: walks the sorted list and returns 1 if any extent contains `block`, 0 otherwise. Because the list is sorted, it stops early when `block < fbr->start`.

    You need to implement the following three functions:

    * `ext4_fbr_init_list(head, count, bitmap, max_blocks)`: scan the block bitmap bit-by-bit using `test_bit()`. Each run of consecutive zero bits (free blocks) becomes a new `ext4_free_block_range` node appended to the list with `list_add_tail()`. The list ends up sorted by starting block number because you scan the bitmap in order. Return 0 on success, `-ENOMEM` if any allocation fails (and clean up partial work with `ext4_fbr_destroy`).

    * `ext4_fbr_mark_used(head, count, start, len)`: find the extent containing `[start, start+len)`. Three cases:
        1. Blocks at the start of the extent: adjust `fbr->start += len` and `fbr->len -= len`.
        2. Blocks at the end: adjust `fbr->len -= len`.
        3. Blocks in the middle: shrink the original extent and insert a new node for the remainder (requires `kmalloc`, which can fail; return `-ENOMEM` in that case).
        If the entire extent is consumed, remove and free the node. Return `-ENOENT` if the blocks are not found free.

    * `ext4_fbr_mark_free(head, count, start, len)`: find the sorted insertion point. Four merge cases:
        1. Merges with the previous extent only: extend `prev->len += len`.
        2. Merges with the next extent only: `next->start = start`, `next->len += len`.
        3. Merges with both: `prev->len += len + next->len`, delete `next`.
        4. Merges with neither: allocate a new node and insert it.
        Return `-ENOMEM` if a new node is needed but allocation fails.

    The `EXPORT_SYMBOL` calls after each function are already in place.

### Part 5: Add the Kernel Configuration Option

17. Open `fs/ext4/Kconfig` and add a new configuration entry at the end of the file.

        vim ~/linux-6.8.0-94/fs/ext4/Kconfig

    Add the following block:

        config EXT4_FREE_EXTENT_LIST
        	bool "Use free block range list for ext4 allocation (EXPERIMENTAL)"
        	depends on EXT4_FS
        	default n
        	help
        	  This option replaces the in-memory buddy bitmap used by ext4's
        	  multiblock allocator with a sorted linked list of free block
        	  ranges. On fragmented filesystems, this changes allocation
        	  performance from O(1) to O(n) per operation.

        	  WARNING: Enabling this will degrade filesystem performance.

        	  If unsure, say N.

    Be careful with indentation. Kconfig uses a single tab for the option keyword and a tab followed by two spaces for the help text body.

### Part 6: Modify Existing Kernel Files

18. Open `fs/ext4/ext4.h`. In `struct ext4_group_info`, add fields for the free block range list. Insert these lines after the `bb_largest_free_order_node` field and *before* `bb_counters[]` (the flexible array member must remain last).

        vim ~/linux-6.8.0-94/fs/ext4/ext4.h

    Add:

        #ifdef CONFIG_EXT4_FREE_EXTENT_LIST
        	struct list_head bb_fbr_list;
        	int bb_fbr_count;
        #endif

19. Open `fs/ext4/mballoc.h`. Add a conditional include for the new header at the end of the file, just before the final `#endif` of the include guard.

        vim ~/linux-6.8.0-94/fs/ext4/mballoc.h

    Add:

        #ifdef CONFIG_EXT4_FREE_EXTENT_LIST
        #include "ext4_free_block_range.h"
        #endif

20. Open `fs/ext4/mballoc.c`. In the `ext4_mb_generate_buddy()` function, add code to build the free block range list from the same bitmap. Insert the following lines after `mb_update_avg_fragment_size(sb, grp);` and before `clear_bit(EXT4_GROUP_INFO_NEED_INIT_BIT, ...)`:

        vim ~/linux-6.8.0-94/fs/ext4/mballoc.c

    Add:

        #ifdef CONFIG_EXT4_FREE_EXTENT_LIST
        	INIT_LIST_HEAD(&grp->bb_fbr_list);
        	grp->bb_fbr_count = 0;
        	ext4_fbr_init_list(&grp->bb_fbr_list, &grp->bb_fbr_count, bitmap, max);
        #endif

    This scans the same bitmap that the buddy generator just processed and builds a sorted linked list of free block ranges. The variable `bitmap` (the block bitmap pointer) and `max` (the number of clusters per group) are already in scope from the function's parameters and local variables.

21. In the `mb_find_extent()` function, add the free block range list search at the very beginning of the function body, right after the opening brace. The new code provides an early return when the configuration option is enabled, and an `#else` before the original variable declarations allows the original code to compile when the option is disabled.

    Add after the opening `{`:

        #ifdef CONFIG_EXT4_FREE_EXTENT_LIST
        	struct ext4_free_block_range *fbr;

        	assert_spin_locked(ext4_group_lock_ptr(e4b->bd_sb, e4b->bd_group));
        	BUG_ON(ex == NULL);

        	ex->fe_group = e4b->bd_group;
        	fbr = ext4_fbr_find_by_goal(&e4b->bd_info->bb_fbr_list,
        				    block, needed);
        	if (fbr && (unsigned int)block >= fbr->start &&
        	    (unsigned int)block < fbr->start + fbr->len) {
        		ex->fe_start = block;
        		ex->fe_len = (fbr->start + fbr->len) - block;
        	} else {
        		ex->fe_start = 0;
        		ex->fe_len = 0;
        	}
        	return ex->fe_len;
        #else

    **Important:** The clipping logic (`ex->fe_start = block`) is critical. The original `mb_find_extent` always returns an extent starting at or after the `block` parameter. Some callers (like `ext4_mb_find_by_goal`) use a `BUG_ON(ex.fe_start != goal)` assertion, so we must clip our result to start from the requested `block` position. If `ext4_fbr_find_by_goal` returns an extent that doesn't contain `block`, we return zero (block is not free).

    And add `#endif` just before the closing `}` of the function, after the last `return ex->fe_len;`. This wraps the entire original function body in the `#else` branch.

22. In the `mb_free_blocks()` function, add code to update the free block range list when blocks are freed. Insert the following lines after `e4b->bd_info->bb_first_free = first;` and before the `/* let's maintain fragments counter */` comment:

    Add:

        #ifdef CONFIG_EXT4_FREE_EXTENT_LIST
        	ext4_fbr_mark_free(&e4b->bd_info->bb_fbr_list,
        			   &e4b->bd_info->bb_fbr_count, first, count);
        #endif

23. In the `ext4_mb_mark_diskspace_used()` function, add code to update the free block range list when blocks are allocated. Insert the following lines just before the final `return err;` at the end of the function:

    Add:

        #ifdef CONFIG_EXT4_FREE_EXTENT_LIST
        	{
        		struct ext4_group_info *grinfo;

        		grinfo = ext4_get_group_info(sb, ac->ac_b_ex.fe_group);
        		if (grinfo) {
        			ext4_lock_group(sb, ac->ac_b_ex.fe_group);
        			ext4_fbr_mark_used(&grinfo->bb_fbr_list,
        					   &grinfo->bb_fbr_count,
        					   ac->ac_b_ex.fe_start,
        					   ac->ac_b_ex.fe_len);
        			ext4_unlock_group(sb, ac->ac_b_ex.fe_group);
        		}
        	}
        #endif

    Very Important: The `ext4_lock_group`/`ext4_unlock_group` calls are essential. At this point in the function the per-group spinlock has already been released (after the bitmap update earlier). Without re-acquiring the lock, concurrent allocators could corrupt the free block range list.

24. Open `fs/ext4/Makefile`. Add the build rule for `ext4_free_block_range.c` when the configuration option is enabled.

        vim ~/linux-6.8.0-94/fs/ext4/Makefile

    Add the following line alongside the other `ext4-$(CONFIG_...)` entries:

        ext4-$(CONFIG_EXT4_FREE_EXTENT_LIST)	+= ext4_free_block_range.o

### Part 7: Build and Test the Stock Kernel

25. Create a second copy of the kernel source tree for the sabotaged kernel. Having separate trees for each configuration avoids rebuilding when switching between them.

        cp -r ~/linux-6.8.0-94 ~/linux-6.8.0-94-sabotaged

    Build the stock kernel using `virtme-ng`. The `--kconfig` flag generates a minimal `.config` from scratch. We pass `--configitem CONFIG_EXT4_FS=y` because the default minimal config does not enable ext4. Since `CONFIG_EXT4_FREE_EXTENT_LIST` defaults to `n`, the stock kernel is built without the sabotage.

        cd ~/linux-6.8.0-94
        vng --kconfig --configitem CONFIG_EXT4_FS=y
        vng --build

    The `ccache` utility is configured on the server to speed up repeated compilations if you build at the root of your home directory `~/`.

26. Boot the stock kernel and verify that it works. The `--memory` flag gives the virtual machine enough RAM.

        vng --memory 4G -- uname -r

    You should see the kernel version string printed (e.g. `6.8.12+`). The kernel should boot and shut down cleanly.

### Part 8: Build and Test the Sabotaged Kernel

27. Build the sabotaged kernel in the second tree. The `--kconfig` command generates a `.config` from scratch, and `--configitem` overrides specific configuration options. Then `--build` compiles the kernel.

        cd ~/linux-6.8.0-94-sabotaged
        vng --kconfig --configitem CONFIG_EXT4_FS=y --configitem CONFIG_EXT4_FREE_EXTENT_LIST=y
        vng --build

28. Boot the sabotaged kernel and verify that it works.

        vng --memory 4G -- uname -r

29. Verify that your free block range list functions are compiled into the kernel by checking the symbol table.

        vng --memory 4G -- grep ext4_fbr /proc/kallsyms

    You should see lines showing `ext4_fbr_init_list`, `ext4_fbr_destroy`, `ext4_fbr_find_by_goal`, `ext4_fbr_is_free`, `ext4_fbr_mark_used`, and `ext4_fbr_mark_free` symbols.

### Part 9: Run the Grader Sanity Check

30. Run the grader sanity check to verify your implementation handles basic create-delete-create patterns without corrupting the filesystem. This creates 500 small files, deletes half, creates more in the gaps, then unmounts and runs `e2fsck`.

    On the stock kernel:

        cd ~/linux-6.8.0-94
        vng --memory 4G -- bash ~/project-2-*/\.github/scripts/vm_grader.sh

    On the sabotaged kernel:

        cd ~/linux-6.8.0-94-sabotaged
        vng --memory 4G -- bash ~/project-2-*/\.github/scripts/vm_grader.sh

    Both should print `GRADER_SANITY_PASS`. If the sabotaged kernel fails, your split/merge logic has a bug. Common issues: off-by-one errors in extent boundaries, forgetting to update the list on free, incorrect merge conditions.

### Part 10: Generate the Patch

31. Go to your kernel source directory and generate a patch containing all your changes. Stage all files first so the patch includes both modified files and new files:

        cd ~/linux-6.8.0-94
        git add -A
        git diff --cached > ~/project-2-*/kernel/changes.patch

    This captures all modifications to `ext4.h`, `mballoc.h`, `mballoc.c`, `Kconfig`, `Makefile`, and the new files `ext4_free_block_range.h` and `ext4_free_block_range.c`.

    Verify the patch looks correct:

        cat ~/project-2-*/kernel/changes.patch

    It should show unified diff hunks for each modified and new file.

### Part 11: Run the High- and Low-Fragmentation Benchmarks

The benchmark creates a tiny ext4 filesystem (128 MB, a single block group) on a ramdisk. Under 'high fragmentation' it fills the group with 20000 small files, deletes every other one (~10000 free extents), then measures 5000 new allocations. Under 'low fragmentation' it allocates into a nearly empty filesystem (1-2 free extents). Both modes use `trace-cmd` to record every `ext4_allocate_blocks` event.

All benchmark runs use a single-vCPU VM pinned to one physical core. This, hopefully, eliminates some cross-core scheduling noise and ensures the linked-list overhead is fully visible.

#### High-fragmentation benchmark:

32. Run on the stock kernel.

        cd ~/linux-6.8.0-94
        taskset -c 0 vng --cpus 1 --memory 4G -- bash ~/project-2-*/benchmark/run_benchmark.sh stock high > "$XDG_RUNTIME_DIR/trace-stock.txt"

33. Run on the sabotaged kernel.

        cd ~/linux-6.8.0-94-sabotaged
        taskset -c 0 vng --cpus 1 --memory 4G -- bash ~/project-2-*/benchmark/run_benchmark.sh sabotaged high > "$XDG_RUNTIME_DIR/trace-sabotaged.txt"

34. Generate results.

        cd ~/project-2-*
        python3 benchmark/plot_results.py "$XDG_RUNTIME_DIR/trace-stock.txt" "$XDG_RUNTIME_DIR/trace-sabotaged.txt" results/ high_frag

    This produces `results/high_frag_latency.csv` and `results/high_frag_cdf.png`. Examine the CDF plot. Do the two curves differ? If so, by how much?

#### Low-fragmentation benchmark:

35. Run on the stock kernel.

        cd ~/linux-6.8.0-94
        taskset -c 0 vng --cpus 1 --memory 4G -- bash ~/project-2-*/benchmark/run_benchmark.sh stock low > "$XDG_RUNTIME_DIR/trace-stock.txt"

36. Run on the sabotaged kernel.

        cd ~/linux-6.8.0-94-sabotaged
        taskset -c 0 vng --cpus 1 --memory 4G -- bash ~/project-2-*/benchmark/run_benchmark.sh sabotaged low > "$XDG_RUNTIME_DIR/trace-sabotaged.txt"

37. Generate results.

        cd ~/project-2-*
        python3 benchmark/plot_results.py "$XDG_RUNTIME_DIR/trace-stock.txt" "$XDG_RUNTIME_DIR/trace-sabotaged.txt" results/ low_frag

    This produces `results/low_frag_latency.csv` and `results/low_frag_cdf.png`. Compare this plot to the high-fragmentation result.

### Part 12: Run the Sparse-Fragmentation Benchmark

The sparse-fragmentation benchmark creates a very different fragmentation pattern: ~50 multi-block free regions spread across the filesystem. How does the linked list perform when the number of extents is small but the spacing between them is large?

> Note: This benchmark intentionally fills the filesystem nearly to capacity so that every allocation is forced through the fragmented regions. You may see `tar: Cannot write: No space left on device` warnings in the VM console. This is expected and does not affect the trace results.

38. Run on the stock kernel.

        cd ~/linux-6.8.0-94
        taskset -c 0 vng --cpus 1 --memory 4G -- bash ~/project-2-*/benchmark/run_benchmark.sh stock sparse > "$XDG_RUNTIME_DIR/trace-stock.txt"

39. Run on the sabotaged kernel.

        cd ~/linux-6.8.0-94-sabotaged
        taskset -c 0 vng --cpus 1 --memory 4G -- bash ~/project-2-*/benchmark/run_benchmark.sh sabotaged sparse > "$XDG_RUNTIME_DIR/trace-sabotaged.txt"

40. Generate results.

        cd ~/project-2-*
        python3 benchmark/plot_results.py "$XDG_RUNTIME_DIR/trace-stock.txt" "$XDG_RUNTIME_DIR/trace-sabotaged.txt" results/ sparse_frag

    This produces `results/sparse_frag_latency.csv` and `results/sparse_frag_cdf.png`. Compare this result to the high- and low-fragmentation plots. Does the relationship between the two kernels change?

### Part 13: Write Your Analysis

41. Create a file `results/Analysis.md` explaining your benchmark results. For each of the three fragmentation scenarios, describe what the CDF plots and latency numbers show, then explain _why_ the two kernels behave the way they do. Ground your explanation in the data structures: how many free extents does the linked list have in each scenario, what is the cost of searching it, and how does that compare to the bitmap? End with a conclusions section that ties the three results together: what determines whether the linked list helps or hurts?

    There is no required length. A clear, concise explanation (a few paragraphs) is better than a long one that repeats the questions back.

### Part 14: Submit

42. Copy your completed files back into your project repository:

        cp ~/linux-6.8.0-94/fs/ext4/ext4_free_block_range.h ~/project-2-*/kernel/ext4_free_block_range.h
        cp ~/linux-6.8.0-94/fs/ext4/ext4_free_block_range.c ~/project-2-*/kernel/ext4_free_block_range.c

43. Verify your repository structure:

        project-2-*/
        ├── ...
        ├── kernel/
        │   ├── ext4_free_block_range.h
        │   ├── ext4_free_block_range.c
        │   └── changes.patch
        └── results/
            ├── high_frag_latency.csv
            ├── high_frag_cdf.png
            ├── low_frag_latency.csv
            ├── low_frag_cdf.png
            ├── sparse_frag_latency.csv
            ├── sparse_frag_cdf.png
            └── Analysis.md

44. Commit and push your changes.

        cd ~/project-2-*
        git add kernel/ext4_free_block_range.h kernel/ext4_free_block_range.c kernel/changes.patch
        git add results/
        git commit -m "Finish Project 2: Death by Fragmentation"
        git push

45. Go to the GitHub Actions page for your repository and verify that the automated grader passes all checks. If any gate fails, read the error output, fix the issue, and push again.

46. Submit the URL of your successful commit on GitHub to our course [LMS](https://ecourse.auca.kg/course/view.php?id=7222).

## Deadlines

Refer to the course LMS (e-Courses) for information about the deadline.
