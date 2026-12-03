"""HRS/SHARE/ELSA stable-source bindings; raw periods and primary frames stay original."""
import csv
import re
from collections import Counter
from pathlib import Path

FIELDS={'analysis_var','target_period','primary_file','primary_period','source_group','source_file','source_identities','source_periods','join_keys','join_type','evidence','source_columns'}

def validate_bindings(record):
    rows=record.get('analysis_source_bindings',[])
    if not isinstance(rows,list):raise ValueError('analysis_source_bindings must be a list')
    if not rows:return []
    db=record.get('database','').upper()
    if db not in {'HRS','SHARE','ELSA'} or record.get('analysis_unit','person_period')!='person_period':raise ValueError('Stable bindings require HRS/SHARE/ELSA person_period')
    groups={g['concept']:g for g in record['source_groups']};plans={p['analysis_var']:p for p in record['definition_plan']}
    signatures=set();column_roles={};frames={}
    for b in rows:
        if not isinstance(b,dict) or set(b)!=FIELDS:raise ValueError('Invalid stable source binding fields')
        keys={'HRS':['HHID','PN'],'SHARE':['mergeid'],'ELSA':['idauniq']}[db]
        if b['join_keys']!=keys or b['join_type']!='left' or not str(b['evidence']).strip():raise ValueError('Stable binding requires original person keys, left join and evidence')
        for name in ['primary_file','source_file']:
            if Path(b[name]).name!=b[name] or not b[name].endswith('.csv'):raise ValueError('Binding must name an original package CSV')
        p=plans.get(b['analysis_var']);g=groups.get(b['source_group'])
        if not p or not g or b['source_group'] not in p['source_groups'] or b['target_period'] not in p.get('periods',[]):raise ValueError('Binding outside explicit result scope')
        if not b['source_periods'] or len(set(b['source_periods']))!=len(b['source_periods']) or not set(b['source_periods'])<=set(g['periods']):raise ValueError('False stable source periods')
        if set(b['source_identities'])!=set(g['source_identities']):raise ValueError('False stable source identities')
        if not b['primary_period']:raise ValueError('Missing original primary period')
        if db=='HRS':
            from hrs_export_contract import CROSS_WAVE_FILES,cross_wave_member
            allowed={cross_wave_member(f):f for f,t in CROSS_WAVE_FILES.items() if t=='uniqPersonID'}
            if b['source_file'] not in allowed or b['primary_file'] not in allowed:raise ValueError('HRS bindings require original uniqPersonID files')
            if any(not i.endswith(' ('+allowed[b['source_file']]+')') for i in b['source_identities']):raise ValueError('Source identity/file mismatch')
        elif b['source_file']!='raw_data.csv' or b['primary_file']!='raw_data.csv':raise ValueError(db+' binding requires original unique package')
        signature=(b['analysis_var'],b['target_period'],b['source_group'])
        if signature in signatures:raise ValueError('Duplicate source binding')
        signatures.add(signature)
        target=b['target_period'];frame=(b['primary_file'],b['primary_period'])
        if target in frames and frames[target]!=frame:raise ValueError('Conflicting primary frames for a result period')
        frames[target]=frame
        columns=b['source_columns'];expected={(a,s) for a in g['raw_variables'] for s in b['source_periods']}
        actual=set()
        for col in columns:
            if set(col)!={'alias','source_period','analysis_column'} or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',col['analysis_column']):raise ValueError('Invalid transported source column')
            pair=(col['alias'],col['source_period']);actual.add(pair)
            role=(b['source_file'],*pair)
            name=col['analysis_column']
            if name in record.get('approved_analysis_vars',[]) or name in keys+['year','Wave_id','ID']:raise ValueError('Transport source column collides with result/identity')
            if name in column_roles and column_roles[name]!=role:raise ValueError('Transport column has conflicting provenance')
            column_roles[name]=role
        if len(columns)!=len(actual) or actual!=expected:raise ValueError('Transport columns must cover each actual alias/source period exactly')
    return rows

def mapped_periods(bindings,variable,group):
    return {b['target_period'] for b in bindings if b['analysis_var']==variable and b['source_group']==group}

def has_coverage(bindings,variable,group,target,pairs):
    return any(all((group,s) in pairs for s in b['source_periods']) for b in bindings if (b['analysis_var'],b['source_group'],b['target_period'])==(variable,group,target))

def read_rows(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def normalize_value(value):
    # CSV missing sentinel and workbook blank are the same missing value; labels stay literal.
    return '' if value is None or str(value) in {'','NA'} else str(value)

def validate_analysis(directory,analysis_rows,analysis_header,record):
    directory=Path(directory);bindings=validate_bindings(record);db=record['database'].upper()
    if not bindings:raise ValueError('No stable bindings')
    book=read_rows(directory/'raw_codebook.csv');by_alias={r['newname']:r for r in book}
    if db=='HRS':
        from hrs_export_contract import validate_package,person_identity,documented_lowercase_periods
        validate_package(directory,allow_merged=False)
        lowercase=documented_lowercase_periods(directory)
        person=lambda row:person_identity(row,lowercase)
    elif db=='ELSA':
        from check_definition_output import read_elsa_codebook,check_elsa_raw_contract
        aliases=read_elsa_codebook(directory/'raw_codebook.csv')
        contract=check_elsa_raw_contract(directory/'raw_data.csv',aliases)
        if not contract['default_wave_id']:raise ValueError('ELSA stable bindings require original Wave_id')
        original=read_rows(directory/'raw_data.csv')
        identities=[(r['idauniq'],r['Wave_id']) for r in original]
        if any(not k[0].strip() or k[0]=='NA' for k in identities) or len(set(identities))!=len(identities):raise ValueError('ELSA original person-wave keys must be nonempty and unique')
        if len({r['ID'] for r in original})!=len(original):raise ValueError('ELSA original ID must be unique')
        person=lambda row:(str(row['idauniq']),)
    else:
        from share_export_contract import read_unique_codebook,validate_unique_package,read_connection_provenance
        aliases,_=read_unique_codebook(directory/'raw_codebook.csv');validate_unique_package(directory,['raw_data.csv'],aliases)
        provenance=read_connection_provenance(directory/'连接说明.html',{(re.fullmatch(r'([^()\s]+) \((.+)\)',r['Variable'])[1],r['newname']) for r in book}) if not {'Period','Match key'}<=set(book[0]) else None
        person=lambda row:(row['mergeid'],)
    period='year' if db=='HRS' else 'Wave_id';keys={'HRS':['HHID','PN'],'SHARE':['mergeid'],'ELSA':['idauniq']}[db]
    analysis=[dict(zip(analysis_header,row)) for row in analysis_rows[1:]]
    audit=read_rows(directory/'analysis_source_values.csv')
    if not audit or not all(k in audit[0] for k in keys+[period]):raise ValueError('Missing source transport audit identity')
    audit_index={}
    for row in audit:
        k=tuple(str(row[x]) for x in keys)+(str(row[period]),)
        if k in audit_index:raise ValueError('Duplicate source transport audit identity')
        audit_index[k]=row
    actual_keys=[tuple(str(row.get(x,'')) for x in keys)+(str(row.get(period,'')),) for row in analysis]
    if len(set(actual_keys))!=len(actual_keys) or set(actual_keys)!=set(audit_index):raise ValueError('Source transport audit differs from actual analysis frame')
    cached={};reports=[];checked_frames=set()
    def load(name):
        if name not in cached:cached[name]=read_rows(directory/name)
        return cached[name]
    for b in bindings:
        target=b['target_period'];primary=[r for r in load(b['primary_file']) if r['Wave_id']==b['primary_period']]
        people=[person(r) for r in primary]
        if not people or len(people)!=len(set(people)):raise ValueError('Missing or duplicate original primary person frame')
        expected={k+(target,) for k in people};actual={k for k in actual_keys if k[-1]==target}
        if expected!=actual:raise ValueError('Stable join expanded, omitted or introduced primary people')
        if db=='ELSA':
            original_ids={person(r):r['ID'] for r in primary}
            if any(str(r.get('ID',''))!=original_ids[person(r)] for r in analysis if str(r.get(period,''))==target):raise ValueError('ELSA analysis ID differs from original primary row')
        checked_frames.add(target)
        source=load(b['source_file']);matched=set()
        for col in b['source_columns']:
            alias=col['alias'];sp=col['source_period'];out=col['analysis_column']
            row=by_alias.get(alias)
            if not row or row['Variable'] not in b['source_identities']:raise ValueError('Source alias does not match original codebook identity')
            if db=='SHARE':
                original=re.fullmatch(r'([^()\s]+) \((.+)\)',row['Variable'])[1]
                periods=provenance[(original,alias)] if provenance is not None else {v.strip() for v in row['Period'].split(',')}
                if sp not in periods:raise ValueError('Source period differs from original connection provenance')
                if any(normalize_value(r.get(alias)) and r['Wave_id'] not in periods for r in source):raise ValueError('Bound source business value outside original source periods')
            selected=[r for r in source if r['Wave_id']==sp];index={}
            for r in selected:
                k=person(r)
                if k in index:raise ValueError('Duplicate actual source person-period')
                index[k]=r[alias]
            if not selected:raise ValueError('Declared source period not found in original file')
            for k in people:
                a=audit_index[k+(target,)]
                if out not in a:raise ValueError('Missing transported source audit column')
                if normalize_value(a[out])!=normalize_value(index.get(k)):raise ValueError('Transported source value differs from original source or unmatched NA')
                if k in index:matched.add(k)
        reports.append({'analysis_var':b['analysis_var'],'period':target,'source_group':b['source_group'],'primary_people':len(people),'matched_people':len(matched),'unmatched_people':len(people)-len(matched)})
    return {'bindings':reports,'unbound_analysis_periods':sorted({k[-1] for k in actual_keys}-checked_frames),'source_values_checked':True}
