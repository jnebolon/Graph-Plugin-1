import pymupdf,re
def parse_bom(pdf):
    d=pymupdf.open(pdf)
    rows=[]
    for pg in d:
        words=pg.get_text('words')  # x0,y0,x1,y1,w,block,line,wno
        # column x positions from header
        hdr={w[4]:w[0] for w in words if w[4] in('Pos.','Amount','Ident-No.','Description','Supplier','Device')}
        if 'Pos.' not in hdr: continue
        cols=[('pos',hdr['Pos.']-2),('qty',hdr['Amount']-2),('pn',hdr['Ident-No.']-2),('desc',hdr['Description']-2),('sup',hdr['Supplier']-2),('des',hdr['Device']-2)]
        hy=[w[3] for w in words if w[4]=='Pos.'][0]
        lines={}
        for w in words:
            if w[1]<=hy: continue
            key=round(w[1],0)
            lines.setdefault(key,[]).append(w)
        cur=None
        for y in sorted(lines):
            ws=sorted(lines[y],key=lambda w:w[0])
            rec={k:'' for k,_ in cols}
            for w in ws:
                c=[k for k,x in cols if w[0]>=x][-1]
                rec[c]+=(' ' if rec[c] else '')+w[4]
            if re.fullmatch(r'\d+',rec['pos']):
                cur=rec; rows.append(cur)
            elif cur:
                for k in ('pn','desc','sup','des'):
                    if rec[k]: cur[k]+=(' ' if k!='des' else '')+rec[k]
    for r in rows:
        r['designations']=[re.sub(r'\(\d+\)','',x).strip() for x in re.split(r'[,\s]+',r['des']) if x.strip()]
    return rows
if __name__=='__main__':
    import json,sys
    for f in sys.argv[1:]:
        rows=parse_bom(f); print(f,len(rows))
        for r in rows: print(r['pos'],r['qty'],r['pn'],'|',r['sup'],'|',r['designations'][:8],'|',r['desc'][:50])
