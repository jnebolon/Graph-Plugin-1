"""Build the self-contained graph viewer (one HTML file with every panel's data embedded)."""
import json,os,sys
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import cfg
blocks=[]
for p in cfg.PANELS:
    g=cfg.load(f'{p}_graph.json'); v=cfg.load(f'{p}_validation.json') if os.path.exists(cfg.path(f'{p}_validation.json')) else dict(rows=[],renames=[])
    dev={}
    for t,d in g['devices'].items():
        dev[t]=dict(c=d['category'],pn=d.get('pn') or [],desc=(d['bom'][0]['description'] if d.get('bom') else ''),sup=(d['bom'][0]['supplier'] if d.get('bom') else ''),
                    sh=d['sheets'],pins=d['pins'],fn=d['functions'],al=d.get('pin_aliases',{}),
                    mod=[m for r in sorted(d.get('equipment_bom',[]),key=lambda r: bool(__import__('re').search(r'fitting|bracket|mount|kit|accessor|gauge',r['item'],2))) for m in [str(r['model'] or '')] if m] ,pid=d.get('on_pid'),pids=d.get('pid_sheets') or [],
                    eq=[dict(item=r['item'],mfr=r['manufacturer'],model=r['model'],tag=r['tag'],sys=r['system'],m=r['match']) for r in d.get('equipment_bom',[])],
                    ds=[[x['doc_number'],x['file']] for x in d.get('datasheets',[])])
    wires=[]
    for w in g['wires']:
        wires.append(dict(n=w['number'],g=w['gauge'],c=w['color'],f=w['field'],net=w['net'],z=w['zones'],
            e=[dict(k=e['kind'],d=e.get('device'),fn=e.get('func'),p=e.get('pin'),s=e.get('sheet'),z=e.get('zone'),ch=e.get('channel_label'),syn=e.get('pin_synthetic',False),inf=bool(e.get('inferred')),net=e.get('net')) for e in w['ends']]))
    so=['error','warning','review','info']
    out=dict(panel=p,source=g['source'],sheets=g['sheets'],devices=dev,wires=wires,
             nets=[dict(id=n['id'],name=n['name'],sig=n['signals'],w=n['wires'],p=n['pins'],sh=n['sheets']) for n in g['nets']],
             jumpers=g['jumpers'],cables=g['cables'],checks=g['checks'],recon=g['tag_reconciliation'],
             coverage=g['datasheet_coverage'],pdfs=g['pdf_swallow_notes'],inferred=g['inferred_devices'],
             validation=v, drc=cfg.load(f'{p}_findings.json')+[f for f in cfg.load('all_findings.json') if f['panel']=='compare'],
             loads={k:cfg.load(f'{p}_dschecks.json')[k] for k in ('ac_breakers','dc_breakers','psus','sources')}, gauge=cfg.load(f'{p}_drc.json')['gauge_checks'])
    s=json.dumps(out,separators=(',',':'))
    blocks.append(f'<script id="data-{p}" type="application/json">'+s.replace('</','<\\/')+'</script>')
html=open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'viewer.html'),encoding='utf-8').read()
title=cfg.J.get('job','Panel')+' – panel graph'
html=html.replace('__TITLE__',title).replace('__PANELS__',json.dumps(cfg.PANELS)).replace('__DATA__','\n'.join(blocks))
out=os.path.join(cfg.DELIVER,'panel_graph_viewer.html'); open(out,'w',encoding='utf-8').write(html); print(out,len(html))
