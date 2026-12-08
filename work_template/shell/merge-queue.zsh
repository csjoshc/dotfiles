# Merge-queue shell fragment, linked into ~/.zshrc.d as NN-<pack>-merge-queue.zsh.
# It only plans and validates a batch of open pull requests: the owner runs the merge commands it prints.
merge-queue() {
  command dt merge-queue plan "$@"
}
