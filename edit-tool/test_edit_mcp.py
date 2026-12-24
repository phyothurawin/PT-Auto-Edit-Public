import pytest,json
import editor as ed
import edit_mcp as m


def test_edit(tmp_path,monkeypatch):
    monkeypatch.setattr(ed,"out_folder",lambda d:d)
    p=dict(source="temp.mp4",duration=10,segs=[[0,10]],layers=[],subs={})
    (tmp_path/"project.json").write_text(json.dumps(p))
    base=m.call(ed,tmp_path,"edit_project",{})
    def go(r,action,**kw):
        return m.call(ed,tmp_path,"timeline",dict(project=base["project"],options=dict(revision=r["revision"],action=action,**kw)))
    r=go(base,"cut",ranges=[[3,4],[5,6]])
    with pytest.raises(ValueError):ed.save(tmp_path,p)
    with pytest.raises(ValueError):go(base,"undo")
    assert len(r["segments"])==3
    r=go(r,"audio",gain=.5,level=True)
    assert r["audio"]["gain"]==-6.02
    r=go(r,"effect",kind="blur",t0=1,t1=2,strength=.4)
    r=go(r,"layer",index=0,off=True)
    assert r["layers"][0]["off"]
    for i in range(4):r=go(r,"undo")
    assert not r["layers"] and len(r["segments"])==1 and not r["audio"]
    with pytest.raises(ValueError):go(r,"trim",seg=-1,s=1)
    with pytest.raises(ValueError):go(r,"cut",ranges=[[1,3],[2,4]])

def test_bridge(tmp_path,monkeypatch):
    import server,pt_mcp,threading,http.client
    from http.server import ThreadingHTTPServer
    monkeypatch.setattr(pt_mcp,"token_file",lambda:tmp_path/"test.key")
    monkeypatch.setattr(ed,"settings",lambda:{"recent":[str(tmp_path)]})
    monkeypatch.setattr(ed,"out_folder",lambda d:d)
    monkeypatch.setattr(m,"ACTIVE",{})
    p=dict(source="temp.mp4",duration=10,segs=[[0,10]],layers=[],subs={})
    (tmp_path/"project.json").write_text(json.dumps(p))
    with ThreadingHTTPServer(("127.0.0.1",0),server.H) as listener:
        port=listener.server_port
        monkeypatch.setattr(pt_mcp,"EDIT_PORT",port)
        threading.Thread(target=listener.serve_forever,daemon=True).start()
        try:
            con=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
            con.request("POST","/api/ed/mcp-window",json.dumps(dict(proj=str(tmp_path),focus=True)),
                        {"Content-Type":"application/json","Origin":f"http://127.0.0.1:{port}"})
            response=con.getresponse()
            assert response.status==200,response.read()
            con.close()
            def bridge(name,**args):
                return json.loads(pt_mcp.bridge(0,name,args,timeout=5)["content"][0]["text"])
            r=bridge("edit_project")
            assert bridge("timeline",project=r["project"],options=dict(action="trim",seg=0,s=1,revision=r["revision"]))["segments"]==[[0,1,10]]
            con=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
            con.request("POST","/api/mcp-tool","{}",{"Content-Type":"application/json"})
            assert con.getresponse().status==403
            con.close()
        finally:listener.shutdown()
