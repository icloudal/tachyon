# Workflows with approval

A workflow runs job templates one after another and can wait for a person in between. The usual three steps:

1. Job template in **Check mode**: what would change?
2. **Approval**: a person looks at the result and decides
3. The same job template with **Apply**

## Create one

**Run › Workflows › New workflow** guides you through it until the workflow has run once:

1. You need at least one job template. A workflow only starts what already exists.
2. Enter a name, choose the flow and a job template, then save. **Check, approve, apply** creates the three steps above,
   **Check, then apply** leaves out the approval, **Own flow** starts empty.
3. Change the steps or add more, also with other job templates.
4. Click **Start** at the top.

If you work alone, choose **Check, then apply**: the person who starts a workflow cannot approve it.

For every step you decide when it runs:

| Setting | Use it for |
|---|---|
| If everything has succeeded so far | the normal case |
| Only after a failure (e.g. rollback) | undoing something |
| Always (e.g. clean-up, notification) | cleaning up |

An approval has a question, for example "Roll out the patch to production?", and a deadline in hours. Without a decision
by then it counts as denied. 0 means no deadline.

These settings are under **More options** in a step. The number of a step is the same as in the picture above.

Drag a step by the dots on its left to change the order, or use the arrows. The pencil opens the step for editing. The
picture above the steps shows the flow: the upper line while everything succeeds, the lower line after a failure.

## Approve

A waiting approval appears as a number next to **Workflows** in the navigation. Open the run, look at the job of the first
step and choose **Approve** or **Deny**.

Maintainers and owners can approve, but not the person who started the workflow. So there are always two people involved.
A notification channel with the event **Approval needed** tells them.
