"""Avoid repeated Panda3D loader entry-point discovery when none are installed."""


def cachePythonFileTypesScan(loader_class):
    """Make Panda's Python loader entry-point scan run once per process.

    Panda only sets ``_loadedPythonFileTypes`` when it registers at least one
    entry point.  In installations with no third-party loaders, each Loader
    instance therefore enumerates package metadata again.
    """
    if getattr(loader_class, '_piratesCachedPythonFileTypesScan', False):
        return

    original = loader_class._loadPythonFileTypes.__func__

    def loadPythonFileTypes(cls):
        if cls._loadedPythonFileTypes:
            return
        original(cls)
        # Mark only after the original scan succeeds so failures can be retried.
        cls._loadedPythonFileTypes = True

    loader_class._loadPythonFileTypes = classmethod(loadPythonFileTypes)
    loader_class._piratesCachedPythonFileTypesScan = True
