import pymupdf,re
def parse_fw(pdf):
    d=pymupdf.open(pdf); out=[]
    for i,pg in enumerate(d):
        words=pg.get_text('words')
        title=[w for w in words if w[1]<120]
        # device tag = big text near top-left (line with largest size) -> use first token of 2nd line
        txt=pg.get_text('text').split('\n')
        dev=None
        for t in txt[:6]:
            m=re.match(r'^([A-Z]{1,4}-\d{2,3}[A-Z]?|SKID COOLING|[A-Z]{1,4}-\d+)',t.strip())
            if m: dev=m.group(1); break
        hdr=[w for w in words if w[4]=='Wire' and w[0]<60]
        if not hdr: continue
        hy=hdr[0][1]
        cols={}
        for w in words:
            if abs(w[1]-hy)<2: cols.setdefault(w[4],w[0])
        x_panel=cols.get('Panel'); xs=sorted(set(w[0] for w in words if abs(w[1]-hy)<2))
        # column starts in order: Wire, Panel terminal, Field terminal, Gauge, Function, Panel side, Schematic
        starts=[]
        for w in sorted([w for w in words if abs(w[1]-hy)<2],key=lambda w:w[0]):
            if w[4] in ('Wire','Panel','Field','Gauge','Function','Schematic') and (not starts or w[0]-starts[-1]>30): starts.append(w[0])
        names=['wire','panel','field','gauge','function','cont','ref'][:len(starts)]
        rows={}
        for w in words:
            if w[1]<=hy+3 or w[1]>hy+400: continue
            if w[4] in ('NOTES','/','VERIFY'): pass
            rows.setdefault(round(w[1]),[]).append(w)
        for y in sorted(rows):
            ws=sorted(rows[y],key=lambda w:w[0]); rec={k:'' for k in names}
            for w in ws:
                k=[n for n,s in zip(names,starts) if w[0]>=s-2]
                if not k: continue
                rec[k[-1]]+=(' ' if rec[k[-1]] else '')+w[4]
            if re.fullmatch(r'\d{1,4}',rec.get('wire','')):
                rec['page']=i+1; rec['device']=dev; out.append(rec)
    return out
if __name__=='__main__':
    import sys
    for r in parse_fw(sys.argv[1])[:30]: print(r)
