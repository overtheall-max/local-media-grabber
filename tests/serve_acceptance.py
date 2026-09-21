"""Manual browser acceptance with a generated local fixture. No production bypass."""
from pathlib import Path
import tempfile

from conftest import media_server
from media_grabber.app import launch
from media_grabber.core import Manager
from media_grabber.engine import Engine
from media_grabber.security import NetworkPolicy


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='grabber-ui-') as temp:
        class Factory:
            def mktemp(self, name):
                path = Path(temp) / name
                path.mkdir()
                return path
        fixture = media_server.__wrapped__(Factory())
        origin, _ = next(fixture)
        print('UI fixture URL:', origin + '/split.mpd', flush=True)
        manager = Manager(Path('downloads/ui-acceptance'), Engine(NetworkPolicy(frozenset({origin}))))
        try:
            launch(manager, 8765)
        finally:
            fixture.close()
