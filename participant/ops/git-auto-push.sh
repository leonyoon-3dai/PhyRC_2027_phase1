#!/usr/bin/env bash
set -euo pipefail

canonical_origin=https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git

approved_origin() {
    local local_url effective_url push_url
    local_url=$(git config --local --get-all remote.origin.url) || return 1
    effective_url=$(git config --get-all remote.origin.url) || return 1
    push_url=$(git config --get-all remote.origin.pushurl) || push_url=
    [[ "$local_url" == "$canonical_origin" && "$effective_url" == "$local_url" &&
        ( -z "$push_url" || "$push_url" == "$canonical_origin" ) ]]
}

install_hook() (
    if ! approved_origin; then
        printf '%s\n' 'Git auto-push requires the canonical PhyRC origin.' >&2
        exit 0
    fi

    local common_dir hook_dir hook temporary
    common_dir=$(git rev-parse --path-format=absolute --git-common-dir)
    common_dir=$(realpath -m -- "$common_dir")
    hook_dir=$(git rev-parse --path-format=absolute --git-path hooks)
    hook_dir=$(realpath -m -- "$hook_dir")
    hook="$hook_dir/post-commit"
    if [[ "$hook_dir" != "$common_dir" && "$hook_dir" != "$common_dir/"* ]]; then
        printf '%s\n' 'Git uses an external hooks directory. Add participant/ops/git-auto-push.sh --push to its post-commit hook to enable auto-push.' >&2
        exit 0
    fi
    if [[ -e "$hook" || -L "$hook" ]]; then
        if [[ -f "$hook" && -x "$hook" ]] && grep -Fqx '# PhyRC managed post-commit hook' "$hook"; then
            exit 0
        fi
        printf '%s\n' 'Git already has a post-commit hook. Add participant/ops/git-auto-push.sh --push to it to enable auto-push.' >&2
        exit 0
    fi

    mkdir -p -- "$hook_dir"
    temporary=$(mktemp "$hook_dir/.phyrc-post-commit.XXXXXX")
    trap 'rm -f -- "$temporary"' EXIT
    cat > "$temporary" <<'HOOK'
#!/bin/sh
# PhyRC managed post-commit hook
helper=HEAD:participant/ops/git-auto-push.sh
git cat-file -e "$helper" 2>/dev/null || exit 0
git show "$helper" | bash -s -- --push
HOOK
    chmod 755 "$temporary"
    ln -T -- "$temporary" "$hook"
    printf '%s\n' 'Installed the PhyRC Git post-commit push hook.'
)

push_commit() {
    local branch commit status
    branch=$(git symbolic-ref --quiet HEAD) || return 0
    if ! approved_origin; then
        printf '%s\n' 'Git auto-push requires the canonical PhyRC origin.' >&2
        return 0
    fi
    commit=$(git rev-parse --verify HEAD)
    if GIT_TERMINAL_PROMPT=0 git -c credential.interactive=never -c remote.origin.mirror=false \
        push --no-follow-tags --recurse-submodules=no origin "$commit:$branch"; then
        return 0
    else
        status=$?
    fi
    printf 'GitHub auto-push failed for %s. Commit %s is available locally for a retry.\n' \
        "${branch#refs/heads/}" "$commit" >&2
    return "$status"
}

case "${1:-}" in
    --install) install_hook ;;
    --push) push_commit ;;
    *) printf 'Usage: %s --install|--push\n' "$0" >&2; exit 2 ;;
esac
