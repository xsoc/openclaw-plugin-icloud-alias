#!/bin/bash
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

# Bootstrap from the fixed upstream, never from the project's ignored copy.
pinned_sync() (
	local tag commit tmp
	tag=$(sed -n 's/^tag: //p' standards/VERSION)
	commit=$(sed -n 's/^commit: //p' standards/VERSION)
	[[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ && $commit =~ ^[a-f0-9]{40}$ ]] || {
		echo "Invalid tag or commit in standards/VERSION" >&2
		exit 1
	}
	tmp=$(mktemp -d) || exit 1
	trap 'rm -rf -- "$tmp"' EXIT
	git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$tag" \
		https://github.com/xsoc/shared-standards "$tmp/src" || exit 1
	[[ $(git -C "$tmp/src" rev-parse "refs/tags/$tag^{commit}") == "$commit" &&
		$(git -C "$tmp/src" rev-parse HEAD) == "$commit" && ! -L "$tmp/src/sync.sh" ]] || {
			echo "Refusing unverified standards bootstrap" >&2
			exit 1
		}
	bash "$tmp/src/sync.sh" "$1" "$PWD/standards"
)

fetch_standards() {
	pinned_sync --fetch
}

scan_files() (
	local file result=0 list
	list=$(mktemp) || exit 1
	trap 'rm -f -- "$list"' EXIT
	project_files '*' >"$list" || {
		echo "Cannot enumerate project files" >&2; exit 1
	}
	while IFS= read -r -d '' file; do
		gitleaks dir "$@" -- "$file" || result=1
	done <"$list"
	exit "$result"
)

common_checks() (
	# shellcheck source=/dev/null
	source standards/common/lint/lib.sh || exit 1
	local security=standards/common/security
	local scripts=('*.sh' '*.bash' bin/icloud-hme)
	local osv=(scan source --offline-vulnerabilities -r .)
	local leaks=(--redact --no-banner --config "$security/gitleaks.toml")
	echo "Shared scan.sh not run: common unsupported (shared-standards #145); running individual tools."
	step "Tool versions: Ruff and shfmt" require_tooling_tools
	step "ShellCheck version" require_tool shellcheck min "$MIN_SHELLCHECK"
	step "Bandit version" require_tool bandit exact "$EXACT_BANDIT"
	step "Gitleaks version" require_tool gitleaks min "$MIN_GITLEAKS" version
	step "OSV version" require_tool osv-scanner min "$MIN_OSV_SCANNER"
	step "Zizmor version" require_tool zizmor exact "$EXACT_ZIZMOR"
	step "Scanner ignores link an issue" python3 "$security/check_ignores.py"
	if [[ -d .github/workflows ]]; then
		step "GitHub Actions" zizmor --offline --quiet .github/workflows
	fi
	lint_tooling
	step "Launcher format" shfmt --diff bin/icloud-hme
	step "ShellCheck" on_files shellcheck -- "${scripts[@]}"
	step "Bandit" on_files bandit -q -ll -c "$security/bandit.yaml" -- '*.py'
	step "Gitleaks history" gitleaks git . "${leaks[@]}" --log-opts=HEAD
	step "Gitleaks index" gitleaks git . "${leaks[@]}" --staged
	scan_files "${leaks[@]}" || failed_steps="$failed_steps Gitleaks-working-tree"
	if [[ ${OSV_OFFLINE:-0} != 1 ]]; then
		osv+=(--download-offline-databases)
	fi
	step "OSV dependencies" osv-scanner "${osv[@]}"
	finish "Common checks"
)

standards_checks() {
	echo "-- Fetch standards"
	fetch_standards || return 1
	standards/sync.sh --check || return 1
	pinned_sync --verify || return 1
	local result=0
	cmp standards/common/templates/issue.md .github/ISSUE_TEMPLATE/issue.md || result=1
	common_checks || result=1
	standards/common/tla/check_tla.sh spec || result=1
	return "$result"
}

status=0
if [[ ${GITHUB_ACTIONS:-false} == true ]]; then
	for check in fetch check verify template lint scans; do
		echo "$check: skipped: standards are checked on the Mac"
	done
	[[ ${REQUIRE_PIN_VERIFY:-0} != 1 && $# == 0 ]] || exit 1
elif [[ $# == 1 && $1 == --fetch ]]; then
	fetch_standards
	exit $?
elif [[ $# != 0 ]]; then
	echo "usage: tools/check_all.sh [--fetch]" >&2
	exit 2
elif ! standards_checks; then
	echo "Standards checks failed or incomplete" >&2
	status=1
fi

npm test || status=1
npm run build || status=1
echo "Gate exit: $status"
exit "$status"
