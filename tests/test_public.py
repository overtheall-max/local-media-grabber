"""Explicit external acceptance; opt in with RUN_PUBLIC=1."""
import json
import os
from pathlib import Path
import time

import pytest

from media_grabber.core import Manager
from media_grabber.engine import Engine
from media_grabber.security import NetworkPolicy, parse_resolves

PUBLIC_URL = 'https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/1080/Big_Buck_Bunny_1080_10s_1MB.mp4'


@pytest.mark.public
@pytest.mark.skipif(os.environ.get('RUN_PUBLIC') != '1', reason='external acceptance is opt-in')
def test_public_sample():
    overrides = parse_resolves([os.environ['TEST_PUBLIC_RESOLVE']]) if os.environ.get('TEST_PUBLIC_RESOLVE') else {}
    manager = Manager(Path('downloads/acceptance'), Engine(NetworkPolicy(dns_overrides=overrides)))
    def wait(id, states):
        until = time.monotonic() + 100
        while time.monotonic() < until:
            task = manager.get(id)
            if task['status'] in states and not manager.busy:
                return task
            time.sleep(.1)
        raise AssertionError(manager.get(id))
    try:
        id = manager.submit(PUBLIC_URL)['id']
        task = wait(id, {'READY', 'FAILED', 'UNSUPPORTED'})
        assert task['status'] == 'READY', task
        manager.start(id, [next(f['format_id'] for f in task['formats'] if f['supported'])])
        result = wait(id, {'COMPLETED', 'FAILED', 'UNSUPPORTED'})
        assert result['status'] == 'COMPLETED', result
        Path('runtime').mkdir(exist_ok=True)
        Path('runtime/public-acceptance.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        manager.close()
