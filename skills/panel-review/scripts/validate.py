import json,sys,os,collections,re; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import cfg
if __name__=='__main__' and not sys.argv[1:]: cfg.skip_without_panels('validate.py')
cfg.require('pymupdf')
from fieldwiring import parse_fw
def validate(panel, fwpdf):
    g=cfg.load(f'{panel}_graph.json')
    W={w['number']:w for w in g['wires']}
    rows=parse_fw(fwpdf)
    res=[]; ren=collections.Counter()
    for r in rows:
        w=W.get(r['wire'])
        dev,_,pin=r['panel'].partition(' ')
        st=dict(wire=r['wire'],field_device=r['device'],fw_panel=f'{dev}:{pin}',fw_gauge=r['gauge'],fw_page=r['page'],fw_ref=r['ref'])
        if not w:
            st['status']='wire_not_in_rev'; res.append(st); continue
        ends=[e for e in w['ends'] if e['kind']!='junction']
        panel_end=[e for e in ends if e.get('device')!=r['device']]
        field_end=[e for e in ends if e.get('device')==r['device']]
        st['graph_panel']=[f"{e.get('device')}:{e.get('pin')}" for e in panel_end]
        st['graph_field']=[f"{e.get('device')}:{e.get('pin')}" for e in field_end]
        st['graph_gauge']=f"AWG {w['gauge']} {w['color']}"
        st['gauge_match']=st['graph_gauge']==r['gauge']
        if st['fw_panel'] in st['graph_panel']: st['status']='match'
        elif not field_end: st['status']='wire_reassigned'   # same number now lands on another device
        else:
            gp=panel_end[0] if panel_end else {}
            if gp.get('pin')==pin and gp.get('device')!=dev:
                st['status']='strip_renamed'; ren[(dev,gp.get('device'))]+=1
            elif gp.get('device')==dev:
                st['status']='terminal_moved'
            else:
                st['status']='panel_end_changed'; ren[(dev,gp.get('device'))]+=1
        res.append(st)
    return res, ren
if __name__=='__main__':
    for panel in sys.argv[1:] or cfg.PANELS:
        fw=cfg.panel(panel).get('field_wiring')
        if not fw:
            cfg.dump(dict(rows=[],renames=[],note='no field-wiring document in job.json'),f'{panel}_validation.json'); print(panel,'no field wiring document'); continue
        res,ren=validate(panel,cfg.job_path(fw))
        print(panel,dict(collections.Counter(r['status'] for r in res)),'gauge/colour differs:',sum(1 for r in res if r.get('gauge_match') is False))
        print('  designation changes field-wiring -> schematic:',ren.most_common())
        cfg.dump(dict(rows=res,renames=[dict(old=a,new=b,count=c) for (a,b),c in ren.most_common()]),f'{panel}_validation.json')
