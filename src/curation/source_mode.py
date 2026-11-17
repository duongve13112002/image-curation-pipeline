"""Which mode decides one file (decision 307): a file directly in a folder-mode source root is free-style, always (general
filters only, never a concept or a tag); a file in a subfolder of a folder-mode source belongs to that folder's concept.
The one place every stage after S2 asks, so no stage derives the rule on its own. Pure, no dependency."""

from __future__ import annotations

FOLDER, FREE_STYLE = "folder", "free_style"  # protocol-bound: `input.sources[].mode`
ROOT_FOLDER = (
    ""  # protocol-bound: the `files.folder` of a file directly in a source root (contracts/README.md)
)

# decision 307 removed `input.folder_mode.root_level_images` (no switch is left); the loader's retired-key message and
# S3's refusal for a caller that skips the loader
ROOT_LEVEL_IMAGES_RETIRED = (
    "decision 307: images directly in a folder-mode source root are always free-style (general filters only, never a "
    "concept or a tag); delete this line"
)


def folder_of(relative_path: str) -> str:
    """The `files.folder` of a relative path (the part before the last `/`; the root is the empty string)."""
    return relative_path.rpartition("/")[0]


def effective_mode(source_mode: str, folder: str) -> str:
    """The mode that decides a file of a source in `source_mode` sitting in `folder` (its `files.folder`)."""
    if source_mode == FOLDER and folder != ROOT_FOLDER:
        return FOLDER
    return FREE_STYLE


def is_concept_folder(source_mode: str, folder: str) -> bool:
    """True when `folder` of a source in `source_mode` is a concept (folder mode, never the root)."""
    return effective_mode(source_mode, folder) == FOLDER
