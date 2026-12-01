from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


@unittest.skipUnless(find_spec('aiohttp'), 'Observatory venv supplies aiohttp')
class VisualFeedbackRouteTest(unittest.IsolatedAsyncioTestCase):
    async def test_immutable_intake_and_frame_binding(self):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer
        from participant.observatory import server

        with TemporaryDirectory() as temp, patch.object(server,'OUT',Path(temp)), patch.object(server,'KEY','test-key'):
            out = Path(temp)
            run = 'atlas-demo0039-a01'
            frames = out/'atlas-continuations'/run/'frames'
            frames.mkdir(parents=True)
            image = b'isolated observation fixture'
            (frames/'000002.jpg').write_bytes(image)
            app = web.Application(client_max_size=16384)
            app.router.add_get('/{path:.*}',server.get)
            app.router.add_post('/api/visual-feedback',server.save_observation)
            async with TestClient(TestServer(app)) as client:
                key = {'X-PhyRC-Origin-Key':'test-key'}
                route = f'/live/frames/{run}/suffix/2.jpg'
                self.assertEqual((await client.get(route)).status,404)
                self.assertEqual(await (await client.get(route,headers=key)).read(),image)
                payload = dict(run_id=run,phase='suffix',step=2,side='left_wrist',observation='  테스트 관측  ',
                               expected_frame_sha256=sha256(image).hexdigest())
                self.assertEqual((await client.post('/api/visual-feedback',headers=key,json=payload)).status,403)
                key['X-PhyRC-Request-Kind']='visual-feedback'
                rejected=dict(payload,expected_frame_sha256='0'*64)
                self.assertEqual((await client.post('/api/visual-feedback',headers=key,json=rejected)).status,409)
                self.assertFalse((out/'atlas/visual-feedback').exists())
                response=await client.post('/api/visual-feedback',headers=key,json=payload)
                self.assertEqual(response.status,201)
                ack=await response.json()
                self.assertEqual(set(ack),{'id','run_id','step','phase','frame_sha256'})
                from participant.ops.atlas_visual_feedback import validate_record
                stored=validate_record(out/'atlas/visual-feedback'/ack['id'])
                self.assertEqual(stored['observation'],payload['observation'])
                self.assertEqual(stored['side'],'left_wrist')
                self.assertEqual(await (await client.post('/api/visual-feedback',headers=key,json=payload)).json(),ack)
