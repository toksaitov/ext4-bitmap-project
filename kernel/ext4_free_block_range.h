/* SPDX-License-Identifier: GPL-2.0 */

#ifndef _EXT4_FREE_BLOCK_RANGE_H
#define _EXT4_FREE_BLOCK_RANGE_H

#include <linux/list.h>
#include <linux/slab.h>
#include <linux/bitmap.h>

/*
 * A free block range represents a contiguous run of free blocks within
 * a block group. Nodes are stored in a sorted linked list ordered by
 * starting block number. This replaces the buddy bitmap when
 * CONFIG_EXT4_FREE_EXTENT_LIST is enabled.
 */
struct ext4_free_block_range {
	struct list_head list;
	unsigned int start; /* first free block in this run */
	unsigned int len;   /* number of contiguous free blocks */
};

/*
 * Allocate and initialize a new free block range node.
 * Returns NULL on allocation failure.
 */
static inline struct ext4_free_block_range *ext4_fbr_alloc(unsigned int start,
							   unsigned int len)
{
	struct ext4_free_block_range *fbr;

	fbr = kmalloc(sizeof(*fbr), GFP_ATOMIC);
	if (!fbr)
		return NULL;
	INIT_LIST_HEAD(&fbr->list);
	fbr->start = start;
	fbr->len = len;
	return fbr;
}

/*
 * Free a block range node. Removes it from its list before freeing.
 */
static inline void ext4_fbr_free(struct ext4_free_block_range *fbr)
{
	list_del(&fbr->list);
	kfree(fbr);
}

/* Build sorted free block range list from an on-disk block bitmap. */
int ext4_fbr_init_list(struct list_head *head, int *count,
		       void *bitmap, unsigned int max_blocks);

/* Destroy all free block range nodes in the list. */
void ext4_fbr_destroy(struct list_head *head, int *count);

/* Find the best extent for a goal-directed allocation. */
struct ext4_free_block_range *ext4_fbr_find_by_goal(struct list_head *head,
						    unsigned int goal,
						    unsigned int len);

/* Check if a specific block is free. */
int ext4_fbr_is_free(struct list_head *head, unsigned int block);

/* Mark blocks as used: remove from the list, split if needed. */
int ext4_fbr_mark_used(struct list_head *head, int *count,
		       unsigned int start, unsigned int len);

/* Mark blocks as free: insert into the list, merge if needed. */
int ext4_fbr_mark_free(struct list_head *head, int *count,
		       unsigned int start, unsigned int len);

#endif /* _EXT4_FREE_BLOCK_RANGE_H */
