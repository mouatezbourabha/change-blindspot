"""Read-only access to commits.

Files are read from the object database, never checked out. Commands that could run programs
configured by the repository (diff drivers, filters, hooks, file system monitors) are not used.
"""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path
from typing import Any

# GitPython looks for git when imported, and fails if there is none. It is located below.
os.environ.setdefault("GIT_PYTHON_REFRESH", "quiet")

import git
from git.exc import GitError

from ..errors import GitHistoryError
from ..executables import find_executable
from ..models import Version
from ..scanner.tree import Entry

GIT_VARIABLE = "BLINDSPOT_GIT"
LINK_MODE = "120000"
SUBMODULE_MODE = "160000"


class CommitTree:
    """The files of one commit, below the analysed directory."""

    def __init__(self, repo: Any, listing: bytes, prefix: str) -> None:
        self._repo = repo
        self._blobs: dict[str, tuple[str, int]] = {}
        self._entries: dict[str, dict[str, Entry]] = defaultdict(dict)
        self.submodules: list[str] = []
        for record in listing.split(b"\0"):
            if not record:
                continue
            header, _, raw_path = record.partition(b"\t")
            mode, _, sha, size = header.decode("ascii").split()
            path = raw_path.decode("utf-8", "surrogateescape").removeprefix(prefix)
            if mode == SUBMODULE_MODE:
                self.submodules.append(path)
                continue
            directory, _, name = path.rpartition("/")
            self._entries[directory][name] = Entry(name, False, mode == LINK_MODE)
            if mode != LINK_MODE:
                self._blobs[path] = (sha, int(size))
            while directory:
                parent, _, name = directory.rpartition("/")
                self._entries[parent][name] = Entry(name, True)
                directory = parent

    @property
    def paths(self) -> list[str]:
        return list(self._blobs)

    def entries(self, directory: str) -> list[Entry]:
        return list(self._entries.get(directory.rstrip("/"), {}).values())

    def size(self, path: str) -> int:
        return self._blobs[path][1]

    def read(self, path: str) -> bytes:
        try:
            return self._repo.odb.stream(bytes.fromhex(self._blobs[path][0])).read()
        except (KeyError, ValueError, GitError) as error:
            raise OSError(f"Could not read {path} from Git.") from error


class GitRepository:
    def __init__(self, root: Path) -> None:
        self.root = root
        try:
            executable = find_executable("git", GIT_VARIABLE, root)
            if not executable:
                raise GitHistoryError(f"Git was not found. Install it, or set {GIT_VARIABLE}.")
            git.refresh(executable)
            self._repo: Any = git.Repo(root, search_parent_directories=True)
        except PermissionError as error:
            raise GitHistoryError(str(error)) from error
        except (GitError, OSError, ValueError) as error:
            raise GitHistoryError(f"Not a Git repository: {root}") from error
        if self._repo.bare:
            raise GitHistoryError("Bare repositories have no files to compare.")
        self.top = Path(self._repo.working_tree_dir).resolve()
        relative = root.relative_to(self.top).as_posix()
        self._prefix = "" if relative == "." else relative + "/"
        self._repo.git.update_environment(
            GIT_DIR=str(self._repo.git_dir),
            GIT_NO_LAZY_FETCH="1",
            GIT_OPTIONAL_LOCKS="0",
            GIT_TERMINAL_PROMPT="0",
        )

    def __enter__(self) -> GitRepository:
        return self

    def __exit__(self, *_: object) -> None:
        self._repo.close()

    def resolve(self, ref: str) -> Version:
        """Turn a branch, a tag or a revision such as ``HEAD~1`` into a commit."""
        try:
            commit = self._repo.git.rev_parse(
                "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"
            )
        except (GitError, ValueError) as error:
            raise GitHistoryError(f"Unknown commit, branch or tag: {ref!r}") from error
        return Version(label=ref, commit=commit)

    def merge_base(self, a: Version, b: Version) -> Version:
        try:
            commit = self._repo.git.merge_base(a.commit, b.commit).splitlines()[0]
        except (GitError, IndexError) as error:
            raise GitHistoryError(f"{a.label} and {b.label} have no common commit.") from error
        return Version(label=f"merge-base({a.label}, {b.label})", commit=commit)

    def tree(self, version: Version) -> CommitTree:
        arguments = ["-r", "-z", "-l", "--full-tree", version.commit]
        if self._prefix:
            arguments += ["--", self._prefix]
        try:
            listing: bytes = self._repo.git.ls_tree(
                *arguments, stdout_as_string=False, strip_newline_in_stdout=False
            )
        except GitError as error:
            raise GitHistoryError(f"Could not list the files of {version.label}.") from error
        return CommitTree(self._repo, listing, self._prefix)
