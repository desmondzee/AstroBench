"""Publish step: web derivatives, the site's manifest and vote index, and the media upload."""

# Top-level folders of the media tree that `publish build` owns: a build removes files in them that it did
# not write, and `publish upload --prune` removes remote objects in them that no longer exist locally.
MANAGED_DIRS = ("v", "z", "h", "runs", "targets")
