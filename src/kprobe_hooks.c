// SPDX-License-Identifier: GPL-2.0
/*
 * kprobe_hooks.c - the uid queries answered through a kprobe on find_user().
 *
 * The inline tier patches find_user() itself and keeps the original body in a
 * copy; the tables tier patches the four syscall entries that call it. This
 * tier leaves both alone: a kprobe on find_user() rewrites the uid argument
 * before the body runs, the same substitution the tables tier makes at the
 * syscall boundary. It is the last fallback, so it only runs when neither of
 * the better mechanisms installed; on a device with the inline tier in place
 * this probe never exists.
 *
 * The handler runs with preemption disabled, so the query stays what the
 * inline hook does: the tag read, an RCU read side around the snapshot, and
 * no sleeping call on any path.
 */
#include <linux/kernel.h>
#include <linux/kprobes.h>
#include <linux/module.h>

#include "tosya.h"
#include "tier.h"

static int find_user_kprobe_pre(struct kprobe *p, struct pt_regs *regs)
{
	u32 uid, repl;

	(void)p;
	if (!static_branch_unlikely(&tosya_active_key))
		return 0;
	uid = (u32)regs->regs[0];
	repl = policy_query((uid_t)uid);
	regs->regs[0] = tosya_select((u64)repl, (u64)uid, repl);
	return 0;
}

static struct kprobe g_find_user_kp = {
	.symbol_name = "find_user",
	.pre_handler = find_user_kprobe_pre,
};

static int uid_kprobe_install(void)
{
	int rc = register_kprobe(&g_find_user_kp);

	if (rc)
		pr_warn("tosya: find_user kprobe did not register (%d)\n", rc);
	return rc;
}

static void uid_kprobe_remove(void)
{
	unregister_kprobe(&g_find_user_kp);
}

TOSYA_TIER(tosya_tier_uid_kprobe, TOSYA_TIER_UID, "kprobe", "kprobe find_user",
	   25, uid_kprobe_install, uid_kprobe_remove);
