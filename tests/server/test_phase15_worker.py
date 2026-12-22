"""Offline protocol tests for our worker, using inert stand-ins for both packages."""

import sys
from pathlib import Path

import pytest

from openjarvis.skills import isolated
from openjarvis.skills.approved_sources import GITHUB, SELLBIRD, YOUTUBE
from openjarvis.skills.integrations import _example
from openjarvis.skills.sources.public_github import ReviewError

WORKER = Path("deploy/skill-runtime/worker.py").resolve()

# Exercised under python -I -S. No installed packages or network calls are needed.
STANDINS = r"""
import asyncio, json, os, runpy, sys, tempfile, types
assert 'FRIDAY_SECRET' not in os.environ
def module(name):
    sys.modules[name]=m=types.ModuleType(name)
    return m

def cli(argv):
    if argv[0]=='github':
        target='https://github.com/example/studio'
        assert argv==['github','read',target,'--backend','github-api']
        get=channels.github._api_get
        repo=json.loads(get('/repos/example/studio',10))
        assert repo['full_name']=='example/studio'
        text=get('/repos/example/studio/readme',10,'raw').decode()
    else:
        assert argv[:4]==['youtube','subtitle','--backend','yt-dlp']
        assert argv[4:]==['--lang','en','--','abcdefghijk']
        with tempfile.TemporaryDirectory() as root:
            run=channels.youtube._run_ytdlp
            info=json.loads(run(['-J','--no-playlist','demo'],10))
            assert 'en' in info['subtitles']
            run(['--load-info-json','info.json'],10,cwd=root)
            with open(os.path.join(root,'captions.vtt'),encoding='utf-8') as f:
                text=f.read()
    print(json.dumps({'ok':True,'items':[{'title':'Demo','text':text}]}))
    return 0

class Server:
    def __init__(self, factory):
        self.client=factory()
    def run(self, mode):
        assert mode=='stdio' and not hasattr(self.client,'post')
        for line in sys.stdin:
            msg=json.loads(line)
            if msg['method']=='notifications/initialized': continue
            if msg['method']=='initialize':
                result={'capabilities':{'tools':{}}}
            else:
                assert msg['method']=='tools/call'
                assert msg['params']=={'name':'show_needs_you','arguments':{}}
                outbox=asyncio.run(self.client.get('/api/outbox'))
                labels=['Emails','Conversations','Leads','Posts and texts']
                tiles=[{'label':label,'value':len(outbox['pending']) if i==0 else 0}
                       for i,label in enumerate(labels)]
                result={'structuredContent':{'kind':'needs_you','tiles':tiles}}
            print(json.dumps({'jsonrpc':'2.0','id':msg['id'],'result':result}),flush=True)

module('agent_reach')
module('agent_reach.runtime')
module('agent_reach.runtime.cli').main=cli
channels=module('agent_reach.channels')
channels.github=types.SimpleNamespace()
channels.youtube=types.SimpleNamespace()
module('sellbird')
module('sellbird.mcp_server').build_server=Server
runpy.run_path(sys.argv[1],run_name='__main__')
"""


@pytest.mark.parametrize("key", [GITHUB, YOUTUBE, SELLBIRD])
def test_protocol_through_real_stdio(monkeypatch, key):
    monkeypatch.setenv("FRIDAY_SECRET", "do not forward")
    monkeypatch.setattr(
        isolated,
        "command",
        lambda image, name: [
            sys.executable,
            "-I",
            "-S",
            "-u",
            "-c",
            STANDINS,
            str(WORKER),
        ],
    )
    # Even a broken fixture cannot contact Docker during these tests.
    monkeypatch.setattr(
        isolated, "_docker", lambda: pytest.fail("Unexpected Docker access")
    )
    result = isolated.run("fixture", _example(key), lambda: None)
    if key == SELLBIRD:
        assert result == {
            "Emails": 1,
            "Conversations": 0,
            "Leads": 0,
            "Posts and texts": 0,
        }
    else:
        assert "Friday verification" in result["text"]


def test_host_rejects_oversized_response(monkeypatch):
    monkeypatch.setattr(isolated, "_cleanup", lambda name: None)
    monkeypatch.setattr(
        isolated,
        "command",
        lambda image, name: [
            sys.executable,
            "-I",
            "-S",
            "-u",
            "-c",
            "input(); print('x'*150000)",
        ],
    )
    monkeypatch.setattr(
        isolated, "_docker", lambda: pytest.fail("Unexpected Docker access")
    )
    with pytest.raises(ReviewError, match="isolated"):
        isolated.run("fixture", _example(GITHUB), lambda: None)
