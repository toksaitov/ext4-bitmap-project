COM 274, Linux Kernel Internals: Data Structures for Open Computing
===================================================================
# Project #2: Death by Fragmentation

![Bitmaps vs Extent Lists](.github/assets/title_card.png)

[Sergei Prokofov's](https://raw.githubusercontent.com/rachmiroff/images/refs/heads/main/auca/com-274/spring-2026/ll-project/proc.jpg) [first](https://github.com/toksaitov/sll-project) sabotage was a disappointment. The singly-linked process list he slipped into the scheduler made `fork` and `exit` quadratically slow in theory, but in practice the overhead drowned in scheduling noise. Only beyond ten thousand concurrent processes did the degradation even become measurable, and most real workloads never come close to that. The process abstraction was simply too coarse-grained: a handful of `fork`/`exit` calls per second, each touching the list once. Sergei needed a target with higher frequency and tighter loops. He turned from processes to files. The Linux kernel includes ext4, the default filesystem on most popular Linux distributions, responsible for laying out files and directories on disk. ext4 divides a disk into fixed-size block groups, each containing thousands of 4 KB blocks. Every time a program creates a file, writes data, or deletes anything, ext4 must decide which blocks to allocate or free. Consider a developer extracting a kernel source tarball: `tar xf linux-x.y.tar.xz` unpacks thousands of files across thousands of directories. Each new file allocates disk blocks; each directory entry extends its parent. A single extraction hammers the block allocator tens of thousands of times within seconds. That is the kind of hot path Sergei was looking for.

Sergei was annoyed to discover that "ext" in ext4 stands for "Extended File System," not [extents](https://en.wikipedia.org/wiki/Extent_(file_systems)). The name dates back to the early 1990s, when ext was written as a replacement for the Minix filesystem. ext2 and ext3 used indirect block pointers, not extents. It was only ext4 that introduced extents as a way to describe contiguous runs of blocks efficiently. But the naming coincidence gave Sergei an idea. ext4 tracks which disk blocks are free using a bitmap, one bit per block. A block group with 32768 blocks needs a 4 KB bitmap to track them all. Every operation is _O(1)_: checking whether block 17042 is free is a single bit test. Allocating a block flips one bit. Freeing a block flips it back. The bitmap is compact, contiguous, and cache-friendly. Sergei's plan: replace the in-memory bitmap used by the multiblock allocator with a sorted linked list of free extents, taking the concept that made ext4 fast for file data and misapplying it to free-space tracking. Each extent node is a `{start, length}` pair (16 bytes plus list pointers). He would pitch it as a memory optimization: "On a 90% full filesystem, you have maybe 50 free extents. That is 50 nodes instead of a 4 KB bitmap. We are saving memory while making the code simpler: no more buddy arithmetic!" The pitch is honest under ideal conditions. On a freshly formatted or well-defragmented filesystem, there are indeed few large free extents. But after real-world create-delete-create cycles, free space shatters into thousands of tiny fragments. Unpacking a kernel source tarball writes thousands of files; deleting the build tree frees them all; extracting the next version scatters new allocations across the resulting gaps. The "50-extent" saving inverts into thousands of 16-byte nodes, far exceeding the fixed 4 KB bitmap. Every allocation that was an _O(1)_ bit test becomes an _O(n)_ list traversal. Goal-directed allocation, where the allocator tries to place blocks near a specific target, becomes pathological: the bitmap can jump to any position in constant time, but the list must be walked sequentially, comparing distances.

Your mission is to implement Sergei's filesystem sabotage. Replace ext4's in-memory [buddy](https://en.wikipedia.org/wiki/Buddy_memory_allocation) bitmap with a per-block-group sorted linked list of free block ranges, hidden behind a `CONFIG_EXT4_FREE_EXTENT_LIST` kernel configuration option. The on-disk bitmap remains untouched, so the filesystem stays mountable by stock kernels and passes `e2fsck`. Build both kernels. Measure the damage. Produce the evidence.

In this work, you will

* Learn how the Linux kernel represents files and directories, on disk and in memory, with the help of the ext4 filesystem.
* Learn how the ext4 filesystem tracks free disk blocks using bitmaps.
* Learn how the multiblock allocator (`mballoc`) uses buddy bitmaps for fast block allocation.
* Understand why bitmaps provide _O(1)_ random access and cache-friendly memory layout.
* Understand how fragmentation destroys the performance of linked-list-based free space tracking.
* Learn to modify a core kernel subsystem (ext4) behind a kernel configuration option.
* Learn to benchmark filesystem performance with `trace-cmd` and kernel tracepoints.
* Learn to produce CDF plots for performance comparison.

## Required Tools

All tools are pre-installed on the course server. You will need:

* An SSH client to connect to the [server](https://github.com/auca/com.274/blob/main/Other/Development_Environment.md).

## What to Do

Follow the detailed step-by-step instructions in the [Instructions.md](Instructions.md) file. The goal is to:

1. Complete the provided free block range data structure skeleton for the Linux kernel.
2. Add a `CONFIG_EXT4_FREE_EXTENT_LIST` option to the kernel.
3. Modify ext4's multiblock allocator to use the free block range list when the option is enabled.
4. Build both the stock kernel (option disabled) and the sabotaged kernel (option enabled).
5. Run benchmarks on both kernels and produce a performance comparison.

### What to Submit

Place the following files in your project repository:

* `kernel/ext4_free_block_range.h`: your completed free block range header file.
* `kernel/ext4_free_block_range.c`: your completed free block range implementation.
* `kernel/changes.patch`: a unified diff of all modifications to existing kernel files, generated with `git diff`.
* `results/high_frag_latency.csv`, `results/high_frag_cdf.png`: high-fragmentation benchmark results.
* `results/low_frag_latency.csv`, `results/low_frag_cdf.png`: low-fragmentation benchmark results.
* `results/sparse_frag_latency.csv`, `results/sparse_frag_cdf.png`: sparse-fragmentation benchmark results.
* `results/Analysis.md`: your written analysis of the benchmark results.

Commit and push your changes. Then check the GitHub Actions page to confirm that your commit passes the automated grader checks. Before the deadline, submit a URL pointing to a successful commit on GitHub to the course [LMS](https://ecourse.auca.kg/course/view.php?id=7222) (e-Courses). Remember that passing the GitHub Actions check alone is not enough to earn your points. You must also submit proof in the form of a URL pointing to the commit that passes these checks. The URL must include the commit hash, which serves as cryptographic proof that the repository history was not changed after the deadline. Aside from following the correct submission procedures, your code, patches to the kernel, benchmarking results, and the diagram with the latency CDF must all be correct.

## Deadline

Refer to the course [LMS](https://ecourse.auca.kg/course/view.php?id=7222) for information about the deadline.

## Additional Information

### Web Resources

* [Linux Cross Reference](https://elixir.bootlin.com/linux/v6.8/source)
* [ext4 Data Structures and Algorithms](https://www.kernel.org/doc/html/latest/filesystems/ext4/index.html)
* [trace-cmd Documentation](https://trace-cmd.org/)
* [virtme-ng Documentation](https://github.com/arighi/virtme-ng)

### Documentation

    man 8 mkfs.ext4
    man 8 e2fsck
    man 8 mount
    man 8 umount

### Books

* _Understanding the Linux Kernel, Third Edition by Daniel P. Bovet and Marco Cesati_
* _Linux Kernel Development, Third Edition by Robert Love_
