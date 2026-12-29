#!/usr/bin/env python3
"""Generador preliminar Oracle para exportaciones CSV de Sparx EA."""
import csv, re
from collections import defaultdict
from pathlib import Path
B=Path.home()/'cim_export'
def load(t):
    with (B/(t+'.csv')).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
obj=load('t_object'); att=load('t_attribute'); con=load('t_connector')
byid={o['Object_ID']:o for o in obj}; aa=defaultdict(list)
for a in att:aa[a['Object_ID']].append(a)
normal={o['Object_ID']:o for o in obj if o['Object_Type']=='Class' and not o['Stereotype']}
enums={o['Object_ID']:o for o in obj if o['Object_Type']=='Class' and o['Stereotype']=='enumeration'}
complexes={o['Name']:o for o in obj if o['Object_Type']=='Class' and o['Stereotype'] in ('Compound','CIMDatatype')}
enumnames={o['Name'] for o in enums.values()}
used=set(); warnings=[]
def ident(s, key=''):
    s=re.sub('[^A-Z0-9_]','_',s.upper()) or 'X'
    if not s[0].isalpha():s='X_'+s
    s=s[:30]
    if s in used:
        suffix='_'+str(key or len(used))
        s=s[:30-len(suffix)]+suffix
    while s in used:s=s[:25]+'_'+str(len(used))[-4:]
    used.add(s);return s
names={i:ident(o['Name'],i) for i,o in list(normal.items())+list(enums.items())}
primitive={'String':'VARCHAR2(255 CHAR)','Boolean':'NUMBER(1)','YesNo':'NUMBER(1)','Integer':'NUMBER(10)','Float':'BINARY_DOUBLE','Decimal':'NUMBER','Date':'DATE','DateTime':'TIMESTAMP','Time':'TIMESTAMP','MonthDay':'VARCHAR2(5 CHAR)','Duration':'VARCHAR2(255 CHAR)'}
def expand(a,prefix='',trail=()):
    t=a['Type']; n=prefix+a['Name']
    if t in complexes:
        if t in trail:
            warnings.append('Tipo recursivo: '+n);return [(n,'VARCHAR2(255 CHAR)')]
        out=[]
        for sub in aa[complexes[t]['Object_ID']]:out+=expand(sub,n+'_',trail+(t,))
        return out
    if t in enumnames:return [(n,'VARCHAR2(255 CHAR)')]
    if t not in primitive:warnings.append('Tipo no reconocido: '+n+' '+t)
    return [(n,primitive.get(t,'VARCHAR2(255 CHAR)'))]
lines=['-- DDL preliminar Oracle CIM. REVISAR ANTES DE EJECUTAR.','-- Las longitudes, IDs y aplanamientos son decisiones de diseño.']
for i,o in enums.items():
    t=names[i];lines.append(f'CREATE TABLE {t} (CODE VARCHAR2(255 CHAR) NOT NULL, CONSTRAINT {ident("PK_"+t)} PRIMARY KEY (CODE));')
    for a in aa[i]:
        if a['Stereotype']=='enum':lines.append(f"INSERT INTO {t} (CODE) VALUES ('{a['Name'].replace(chr(39),chr(39)*2)}');")
for i,o in normal.items():
    t=names[i]; cols=['ID NUMBER(19) NOT NULL']; seen={'ID'}
    for a in aa[i]:
        if a['Stereotype']=='enum':continue
        for raw,typ in expand(a):
            col=re.sub('[^A-Z0-9_]','_',raw.upper())[:30]
            if col in seen:
                warnings.append('Columna duplicada: '+t+'.'+col);continue
            seen.add(col);cols.append(col+' '+typ)
    cols.append(f'CONSTRAINT {ident("PK_"+t)} PRIMARY KEY (ID)')
    lines.append('CREATE TABLE '+t+' (\n  '+',\n  '.join(cols)+'\n);')
for c in con:
    if c['Connector_Type']=='Generalization':
        a,b=c['Start_Object_ID'],c['End_Object_ID']
        if a in normal and b in normal:lines.append(f'ALTER TABLE {names[a]} ADD CONSTRAINT {ident("FI_"+c["Connector_ID"])} FOREIGN KEY (ID) REFERENCES {names[b]}(ID);')
        else:warnings.append('Herencia no representada: '+c['Connector_ID'])
def bounds(s):
    s=s.strip().replace('n','*')
    try:
        x=s.split('..');return int(x[0]),(float('inf') if x[-1]=='*' else int(x[-1]))
    except (ValueError,IndexError):return None,None
for c in con:
    if c['Connector_Type'] not in ('Association','Aggregation'):continue
    a,b=c['Start_Object_ID'],c['End_Object_ID']; cid=c['Connector_ID']
    if a not in normal or b not in normal:continue
    amin,amax=bounds(c['SourceCard']);bmin,bmax=bounds(c['DestCard'])
    if amax==1 and bmax is not None and bmax>1: child,parent,required=b,a,amin==1
    elif bmax==1 and amax is not None and amax>1:child,parent,required=a,b,bmin==1
    else:child=parent=None
    if child:
        col=ident('REF_'+cid+'_ID')
        lines.append(f'ALTER TABLE {names[child]} ADD ({col} NUMBER(19){" NOT NULL" if required else ""});')
        lines.append(f'ALTER TABLE {names[child]} ADD CONSTRAINT {ident("FA_"+cid)} FOREIGN KEY ({col}) REFERENCES {names[parent]}(ID);')
        manymin=bmin if child==b else amin; manymax=bmax if child==b else amax
        if manymin and manymin>0:warnings.append('Mínimo de hijos no impuesto: '+cid)
        if manymax!=float('inf'):warnings.append('Máximo de hijos no impuesto: '+cid)
    else:
        t=ident('REL_'+cid)
        lines.append(f'CREATE TABLE {t} (SOURCE_ID NUMBER(19) NOT NULL, DEST_ID NUMBER(19) NOT NULL, CONSTRAINT {ident("PR_"+cid)} PRIMARY KEY (SOURCE_ID,DEST_ID));')
        lines.append(f'ALTER TABLE {t} ADD CONSTRAINT {ident("FS_"+cid)} FOREIGN KEY (SOURCE_ID) REFERENCES {names[a]}(ID);')
        lines.append(f'ALTER TABLE {t} ADD CONSTRAINT {ident("FD_"+cid)} FOREIGN KEY (DEST_ID) REFERENCES {names[b]}(ID);')
        if amax==1:lines.append(f'ALTER TABLE {t} ADD CONSTRAINT {ident("US_"+cid)} UNIQUE (SOURCE_ID);')
        if bmax==1:lines.append(f'ALTER TABLE {t} ADD CONSTRAINT {ident("UD_"+cid)} UNIQUE (DEST_ID);')
        if amin is None or bmin is None:warnings.append('Cardinalidad desconocida: '+cid)
        if (amin and amin>0) or (bmin and bmin>0):warnings.append('Participación mínima no impuesta: '+cid)
        if (amax not in (1,float('inf'))) or (bmax not in (1,float('inf'))):warnings.append('Máximo especial no impuesto: '+cid)
(B/'cim_oracle.sql').write_text('\n'.join(lines)+'\n',encoding='utf-8')
(B/'cim_oracle_avisos.txt').write_text('\n'.join(warnings)+'\n',encoding='utf-8')
print('DDL:',B/'cim_oracle.sql')
print('Avisos:',B/'cim_oracle_avisos.txt')
print('Clases:',len(normal),'Enumeraciones:',len(enums),'Avisos:',len(warnings))
