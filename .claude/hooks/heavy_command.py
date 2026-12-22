"""Classify shell command positions without treating quoted prose as execution."""
import os
import re
import shlex
import stat
from pathlib import Path, PurePosixPath

PACKAGE_MANAGERS = frozenset({'pnpm', 'npm', 'npx', 'yarn', 'bun', 'bunx', 'corepack'})
PACKAGE_VERBS = frozenset({'test', 'build', 'install', 'ci', 'i', 'typecheck', 'lint'})
TEST_RUNNERS = frozenset({'vitest', 'vitest.mjs', 'vitest.js', 'jest', 'jest.js'})
VITEST = frozenset({'vitest', 'vitest.mjs', 'vitest.js'})
VITEST_UPDATE_VALUES = frozenset({'true', 'false', 'new', 'all', 'none'})
# A whole-program typecheck is as heavy as a test run. Matched as the command word, after
# `node` (by basename, so `node .../tsc7/bin/tsc` matches) and through npx / pnpm exec.
PYTHON = re.compile(r'python(\d(\.\d+)?)?$')
PYTHON_TEST_MODULES = frozenset({'pytest', 'unittest'})
PYTHON_TEST_FILE = re.compile(r'(test_.*|.*_test)\.py$')
TYPECHECKERS = frozenset({'tsc', 'tsc7', 'tsgo', 'vue-tsc'})
TYPECHECKER_INFO_FLAGS = frozenset({'--version', '-v', '--help'})
SCRIPT_SUFFIXES = ('.js', '.cjs', '.mjs')

# `with-heavy-lock`'s own read-only flags: none of them ever hold a slot or run a heavy command,
# so none of them may ever be forced into the background, regardless of what a configured
# `background_required.with-heavy-lock` rule says (a `["*"]` rule with no `!` exclusion would
# otherwise catch these too -- docs/specs/2026-09-29-machine-governor.md §7/§8). This is a
# hardcoded floor, not a default a resource-commands.json config can accidentally omit.
WITH_HEAVY_LOCK_READ_ONLY_VERBS = frozenset({'--admit-preview', '--status', '--check-lease', '--classify', '--cpu-check'})

# A project-command that owns its own heavy-slot lock internally (enforced by that project's own
# lint) can carry this marker to opt out of the shared runner. Only the custom-rule branch below
# ever consults it; built-in kinds (turbo, vitest, pnpm test, cdk, next build) are never exempt.
SELF_LOCKING_MARKER_BYTES = 8192
SELF_LOCKING_MARKER = re.compile(rb'(?m)^# keel:self-locking\b')


def is_self_locking(word, cwd):
    """Resolve `word` to a script and check its first 8KiB for the self-locking marker.

    Fails closed: an absolute path is used as-is; a path containing '/' resolves against `cwd`
    (never exempt if `cwd` is missing); a bare name is never exempt, even via PATH. Anything that
    is not a readable regular file (missing, a directory, a FIFO, unreadable) is never exempt.
    Symlinks are followed. The type is checked on the opened descriptor, never before the open,
    and the open is non-blocking, so a path swapped for a FIFO cannot hang the hook.
    """
    if not word:
        return False
    if word.startswith('/'):
        candidate = Path(word)
    elif '/' in word:
        if not cwd:
            return False
        candidate = Path(cwd) / word
    else:
        return False
    try:
        descriptor = os.open(candidate, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return False
        head = os.read(descriptor, SELF_LOCKING_MARKER_BYTES)
    except OSError:
        return False
    finally:
        os.close(descriptor)
    return SELF_LOCKING_MARKER.search(head) is not None


# Any of these words anywhere can move the directory a later relative path resolves against, including
# from inside a group, a loop, a function body, `builtin`, `eval` or a sourced file.
CWD_CHANGING_WORDS = frozenset({'cd', 'pushd', 'popd', 'builtin', 'source', '.', 'eval', '{', '}'})
FUNCTION_DEFINITION = re.compile(r'\w+\s*\(\s*\)')


def may_change_cwd(command, parsed):
    """True if the payload cwd may be stale anywhere in `command`; the exemption is then off for all of it.

    Position is deliberately ignored: a shell keyword, group or function can run a `cd` before a
    segment that follows it in the text. `git -C <dir>` never moves the shell, but over-refusing is
    the safe direction, so it counts too.
    """
    if FUNCTION_DEFINITION.search(strip_heredocs(command)):
        return True
    for segment in parsed:
        if any(word in CWD_CHANGING_WORDS for word in segment):
            return True
        words = without_prefixes(list(segment))
        if words and PurePosixPath(words[0]).name == 'git' and any(w.split('=', 1)[0] == '-C' for w in words[1:]):
            return True
    return False


def strip_heredocs(command):
    output, pending = [], []
    pattern = re.compile(r"(?<!<)<<-?\s*(?!<)(?:'([^']+)'|\"([^\"]+)\"|([\w]+))")
    for line in command.splitlines():
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            continue
        output.append(line)
        pending.extend(next(x for x in match.groups() if x) for match in pattern.finditer(line))
    return '\n'.join(output)


VALUE_FLAGS = frozenset({'--filter', '-F', '--dir', '-C', '--cwd', '--prefix', '--workspace',
                          '-w', '--package', '-p', '--config', '-c', '--userconfig', '-u',
                          '--unset', '--chdir'})
# A flag that changes the directory a following relative path resolves against. Present on
# `env` (`-C`/`--chdir`) and on package managers (`pnpm -C/--dir`, `npm --prefix`, `yarn --cwd`).
CWD_FLAGS = frozenset({'-C', '--chdir', '--dir', '--prefix', '--cwd'})


def without_options(words, boolean_flags=frozenset()):
    result = list(words)
    while result and result[0].startswith('-'):
        first, *result = result
        bare = first.split('=', 1)[0]
        if bare in VALUE_FLAGS and bare not in boolean_flags and '=' not in first and result:
            result = result[1:]
    return result


def has_cwd_flag(words, boolean_flags=frozenset()):
    """True if a leading option in `words` changes the directory a relative path resolves
    against (`-C dir`, `--chdir[=dir]`, `--dir[=dir]`, `--prefix[=dir]`, `--cwd[=dir]`). Walks
    the same leading-option run as `without_options`, so a value-consuming flag before it does
    not shift a later cwd flag out of view."""
    remaining = list(words)
    while remaining and remaining[0].startswith('-'):
        first, *remaining = remaining
        bare = first.split('=', 1)[0]
        if bare in CWD_FLAGS:
            return True
        if bare in VALUE_FLAGS and bare not in boolean_flags and '=' not in first and remaining:
            remaining = remaining[1:]
    return False


def without_prefixes(words):
    while words and (re.match(r'^\w+=', words[0]) or words[0] in {'then', 'do', 'if', '!', 'exec', 'command', 'time'}):
        words = words[1:]
    return words


def is_typechecker(name):
    """`tsc`, `tsc7`, `tsgo`, `vue-tsc`, also as a script file (`tsc.js`) run through `node`."""
    for suffix in SCRIPT_SUFFIXES:
        if name.endswith(suffix):
            name = name[:-len(suffix)]
            break
    return name in TYPECHECKERS


def python_tests(rest):
    """`python -m pytest|unittest` or `python path/test_x.py`; other modules and scripts stay light."""
    for i, word in enumerate(rest):
        if word == '-m':
            return 'unit-tests' if rest[i + 1:i + 2] and rest[i + 1] in PYTHON_TEST_MODULES else None
        if word == '-c':
            return None
        if not word.startswith('-'):
            return 'unit-tests' if PYTHON_TEST_FILE.match(PurePosixPath(word).name) else None
    return None


def inspect_words(words, custom, cwd=None, allow_exempt=True):
    words = without_prefixes(words)
    if not words:
        return None
    name = PurePosixPath(words[0]).name
    rest = words[1:]
    if name == 'with-heavy-lock':
        return None  # The supervisor, not an environment flag, owns nested admission.
    if name == 'eval':
        return _classify(' '.join(rest), custom, cwd, allow_exempt)
    if name in {'echo', 'printf', 'cat', 'rg', 'grep', 'sed', 'awk'}:
        return None
    if name in {'env', 'nice', 'timeout', 'gtimeout', 'nohup'}:
        if name in {'timeout', 'gtimeout'}:
            rest = without_options(rest)[1:]
        elif name == 'nice' and rest[:1] == ['-n']:
            rest = rest[2:]
        elif name == 'env' and has_cwd_flag(rest):
            allow_exempt = False  # -C/--chdir changes where a later relative path resolves.
        return inspect_words(without_options(rest), custom, cwd, allow_exempt)
    if name in PACKAGE_MANAGERS:
        if name == 'yarn' and any(x in rest for x in {'--help', '-h', '--version', '-v'}):
            return None
        manager_boolean = {'-w'} if name == 'pnpm' else frozenset()
        if has_cwd_flag(rest, manager_boolean):
            allow_exempt = False  # -C/--dir/--prefix/--cwd changes the resolution directory.
        rest = without_options(rest, manager_boolean)
        if name == 'yarn' and not rest:
            return 'package-install'
        if rest[:1] in (['exec'], ['run'], ['dlx']):
            if has_cwd_flag(rest[1:]):
                allow_exempt = False  # `exec --prefix <dir>` / `exec -C <dir>` moves resolution too.
            rest = without_options(rest[1:])
        if rest and rest[0].split(':')[0] in PACKAGE_VERBS:
            return 'package-' + rest[0]
        return inspect_words(rest, custom, cwd, allow_exempt)
    if name in TEST_RUNNERS:
        return None if any(x in rest for x in ['--version', '--help', '-h']) else 'unit-tests'
    if is_typechecker(name):
        return None if any(x in TYPECHECKER_INFO_FLAGS for x in rest) else 'typecheck'
    if name in {'pytest', 'py.test'}:
        return None if any(x in rest for x in ['--version', '--help', '-h']) else 'unit-tests'
    if PYTHON.match(name):
        return python_tests(rest)
    if name == 'eslint':
        return None if any(x in rest for x in ['--version', '--help', '-h']) else 'lint'
    if name == 'playwright':
        return 'unit-tests' if rest[:1] == ['test'] and not {'--help', '--list'} & set(rest) else None
    if name in {'node', 'nodejs'}:
        if '--test' in rest:
            return 'unit-tests'
        return inspect_words(without_options(rest), custom, cwd, allow_exempt)
    if name == 'next' and rest[:1] == ['build']:
        return 'build'
    if name == 'cdk' and rest and rest[0] in {'synth', 'diff', 'deploy', 'watch'}:
        return 'cdk'
    if name == 'turbo' and any(x.split(':')[0] in {'test', 'build', 'typecheck', 'lint'} for x in rest):
        return 'workspace-jobs'
    if name in custom and verbs_match(custom[name], rest):
        if allow_exempt and is_self_locking(words[0], cwd):
            return None
        return 'project-command'
    for i, word in enumerate(words):
        if PurePosixPath(word).name in {'bash', 'zsh', 'sh'}:
            for j in range(i + 1, len(words)):
                if words[j] in {'-c', '-lc', '-ic'} and j + 1 < len(words):
                    return _classify(words[j + 1], custom, cwd, allow_exempt)
            return inspect_words(words[i + 1:], custom, cwd, allow_exempt)
    return None


def segments(command):
    lexer = shlex.shlex(strip_heredocs(command), posix=True, punctuation_chars=';&|()\n')
    lexer.whitespace = ' \t\r'
    lexer.whitespace_split = True
    segment = []
    for token in lexer:
        if token and all(c in ';&|()\n' for c in token):
            yield segment
            segment = []
        else:
            segment.append(token)
    yield segment


def _classify(command, custom, cwd, allow_exempt):
    parsed = list(segments(command))
    allow_exempt = allow_exempt and not may_change_cwd(command, parsed)
    for segment in parsed:
        found = inspect_words(segment, custom, cwd, allow_exempt)
        if found:
            return found
    return None


def classify(command, custom=None, cwd=None):
    """`cwd` is the PreToolUse payload's cwd (Claude and Codex both send it); used only to
    resolve a relative self-locking script path. Never guessed from the current process."""
    return _classify(command, custom or {}, cwd, True)


def raw_words(command):
    """Word basenames of text shlex rejected: quoting erased, every shell operator a break."""
    text = re.sub(r"[\"'\\]", '', strip_heredocs(command))
    return [PurePosixPath(word).name for word in re.split(r"[\s;&|()<>`$={}]+", text) if word]


def unparsed_heavy_token(command, custom=None):
    """Name a heavy token anywhere in unparseable text; ignoring word position over-reports by design."""
    found, later = None, set()
    for name in reversed(raw_words(command)):
        if (name in TEST_RUNNERS or name in {'turbo', 'cdk', 'pytest', 'eslint'}
                or PYTHON_TEST_FILE.match(name) or PYTHON.match(name) and later & PYTHON_TEST_MODULES
                or name == 'playwright' and 'test' in later or name == 'node' and '--test' in later or name in (custom or {}) or is_typechecker(name)
                or name in PACKAGE_MANAGERS and (name == 'yarn' or later & PACKAGE_VERBS)
                or name == 'next' and 'build' in later):
            found = name
        later.add(name.split(':')[0])
    return found


def unparsed_rule_name(command, rules):
    """Name the first rule command anywhere in unparseable text."""
    return next((name for name in raw_words(command) if name in rules), None)


def verbs_match(verbs, args):
    """Match the first argument or `*`; a `!word ...` entry excludes args that start with those words."""
    for entry in verbs:
        excluded = entry[1:].split() if entry.startswith('!') else None
        if excluded and args[:len(excluded)] == excluded:
            return False
    return '*' in verbs or bool(args and args[0] in verbs)


def vitest_update_swallows(command):
    """Return the word vitest's `-u`/`--update [type]` would take as its value, or None.

    `vitest run -u a.test.ts` parses as update="a.test.ts" with no file filter, so it runs the whole
    suite. Looks through with-heavy-lock and `sh -c`, which the heavy classification does not need to.
    """
    # shlex drops a trailing comment together with its newline, which would join the next line's words on.
    text = re.sub(r'''(?m)[ \t]#[^'"\n]*$''', '', command.replace('\\\n', ' '))
    for segment in segments(text):
        words = list(segment)
        names = [PurePosixPath(word).name for word in words]
        while 'with-heavy-lock' in names:
            lock = names.index('with-heavy-lock')
            end = lock + 1
            while names[end:end + 1] in (['--hold'], ['--']):
                end += 1
            del words[lock:end], names[lock:end]
        at = next((i for i, name in enumerate(names) if name in VITEST), None)
        if at is None:
            if {'bash', 'zsh', 'sh'} & set(names):
                for flag, script in zip(words, words[1:]):
                    found = vitest_update_swallows(script) if flag in {'-c', '-lc', '-ic'} else None
                    if found:
                        return found
            continue
        if inspect_words(words, {}) != 'unit-tests':
            continue
        for flag, value in zip(words[at + 1:], words[at + 2:]):
            if flag == '--':
                break
            if (flag in {'-u', '--update'} and value not in VITEST_UPDATE_VALUES
                    and not re.match(r'-|\d*[<>]', value)):
                return value
    return None


def background_required(command, rules):
    """Name the rule a command segment matches, looking through a leading with-heavy-lock.

    A `with-heavy-lock` rule matches the runner itself, so every command it may queue is covered at
    once -- except its own read-only flags (`--admit-preview`, `--status`, `--check-lease`, `--classify`), which
    never hold a slot and are never forced into the background, no matter what the rule says."""
    for segment in segments(command):
        words = without_prefixes(segment)
        if words and PurePosixPath(words[0]).name == 'with-heavy-lock':
            if words[1:2] and words[1] in WITH_HEAVY_LOCK_READ_ONLY_VERBS:
                continue
            if 'with-heavy-lock' in rules and verbs_match(rules['with-heavy-lock'], words[1:]):
                return 'with-heavy-lock'
            words = words[2:] if words[1:2] == ['--hold'] else words[1:]
            words = words[1:] if words[:1] == ['--'] else words
        name = PurePosixPath(words[0]).name if words else None
        if name in rules and verbs_match(rules[name], words[1:]):
            return name
    return None
