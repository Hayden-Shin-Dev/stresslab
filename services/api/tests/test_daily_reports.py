import asyncio
import base64
from datetime import datetime
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'debate/src'))
import daily_reports as daily


def bars():
    return [{'at':'2026-11-27T00:00:00Z','open':100,'high':105,'low':99,'price':103},
            {'at':'2026-11-27T06:30:00Z','open':104,'high':108,'low':102,'price':107},
            {'at':'2026-11-27T08:00:00Z','open':110,'high':999,'low':1,'price':111}]


def test_daily_chart_keeps_market_hours_and_real_ohlc():
    facts=daily.chart_facts(bars(),'2026-11-27')
    assert [facts[x] for x in ['open','high','low','close']]==[100,108,99,107]
    assert facts['bar_count']==2 and facts['change_from_open_pct']==pytest.approx(7)
    with pytest.raises(ValueError):daily.chart_facts(bars()[:1],'2026-11-27')
    with pytest.raises(ValueError):daily.chart_facts(bars(),'2026-11-26')
    closing=bars();closing[1]=dict(closing[1],at='2026-11-27T06:30:04Z')
    assert daily.chart_facts(closing,'2026-11-27')['close']==107


def header(uid):
    value=dict(identityProvider='google',userId=uid,userRoles=['authenticated'])
    return {'x-ms-client-principal':base64.b64encode(json.dumps(value).encode()).decode()}


def test_private_report_owner_and_empty_holdings():
    app=FastAPI()
    class Reader:
        async def holdings(self,user):return []
    app.state.deps=SimpleNamespace(reader=Reader(),scheduler_key='private-scheduler')
    daily.install(app)
    class Repo:
        async def list(self,user):return [{'date':'2026-11-27','owner':daily.owner_key(user)}]
    app.state.daily_reports._repo=Repo()
    with TestClient(app) as client:
        assert client.get('/api/me/daily-reports').status_code==401
        first=client.get('/api/me/daily-reports',headers=header('first')).json()
        other=client.get('/api/me/daily-reports',headers=header('other')).json()
        assert first['reports'][0]['owner']!=other['reports'][0]['owner']
        assert client.post('/api/me/daily-reports/generate',headers=header('first'),json={}).status_code==409
        assert client.post('/internal/daily-reports').status_code==403
        assert client.get('/api/me/daily-reports/../../public-cache',headers=header('first')).status_code==404


def test_refuses_unknown_sources_in_generated_analysis():
    report={k:'확인한 사실입니다.' for k in ['summary','chart_review','news_review','disclosure_review']}
    report.update(watch_points=[],source_refs=['unknown'])
    with pytest.raises(ValueError):daily.validate_report(report,[])
    report['source_refs']=[]
    assert daily.validate_report(report,[])==report


def test_report_cache_private_editions_idempotent_and_retry(monkeypatch):
    from azure.core.exceptions import ResourceNotFoundError, ResourceExistsError
    class Blob:
        def __init__(self):self.value=None;self.metadata={}
        async def upload_blob(self,value,overwrite=False,**kw):
            if self.value is not None and not overwrite:raise ResourceExistsError('exists')
            self.value=value;self.metadata=kw.get('metadata',self.metadata)
        async def download_blob(self):
            if self.value is None:raise ResourceNotFoundError('missing')
            return self
        async def readall(self):return self.value
        async def acquire_lease(self,**kw):return self
        async def renew(self):pass
        async def release(self):pass
    class Repo:
        def __init__(self):self.blobs={}
        def blob(self,user,day):return self.blobs.setdefault((user,day),Blob())
    calls=[]
    async def collect(self,code,day):
        calls.append(code)
        if code=='fail':raise ValueError('unavailable')
        return code,daily.chart_facts(bars(),day),[],{}
    class LLM:
        async def complete(self,*args):
            return dict(summary='요약',chart_review='차트',news_review='뉴스 없음',disclosure_review='공시 없음',watch_points=[],source_refs=[])
    monkeypatch.setattr(daily.Collector,'collect',collect)
    async def run():
        service=daily.DailyReports(None);service._repo=Repo();service._llm=LLM()
        h=[dict(asset_id='005930',shares=2)]
        await service.edition('first','2026-11-27',h)
        await service.edition('second','2026-11-27',[dict(asset_id='005930',shares=5)])
        await service.edition('first','2026-11-27',[dict(asset_id='new',shares=9)])
        assert calls==['005930']
        one=json.loads(service.repo.blob('first','2026-11-27').value)
        two=json.loads(service.repo.blob('second','2026-11-27').value)
        assert one['assets'][0]['holding']['shares']=='2'
        assert two['assets'][0]['holding']['shares']=='5'
        assert one['status']=='ready'
        await service.edition('partial','2026-11-27',[dict(asset_id='fail',shares=3)])
        await service.edition('partial','2026-11-27',[dict(asset_id='different',shares=8)])
        part=json.loads(service.repo.blob('partial','2026-11-27').value)
        assert part['status']=='partial' and part['assets'][0]['asset_id']=='fail'
        assert part['assets'][0]['holding']['shares']=='3'
    asyncio.run(run())
