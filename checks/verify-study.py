#!/usr/bin/env python3
"""Independently recompute a completed study from immutable raw evidence.

This offline auditor uses direct half-open reference math (1 m x 1 m cells: floor(x), floor(y);
a cell is congested at >= threshold people), not the application's classifier or metrics
aggregator. It does not create measurements or edit runs.
"""
import argparse
from collections import Counter
import hashlib
import json
from math import floor, isclose
from pathlib import Path


def load(path):
    return json.loads(path.read_text())


def counts(tags):
    """People per occupied 1 m x 1 m cell ('ix,iy') and the number outside the 12 x 6 m floor."""
    result={};outside=0
    assert len(tags)==5 and {t['id'] for t in tags}=={f'tag_{i:02}' for i in range(1,6)}
    for tag in tags:
        x,y=tag['x'],tag['y']
        if not(0<=x<12 and 0<=y<6):
            outside+=1
        else:
            key=f'{floor(x)},{floor(y)}'
            result[key]=result.get(key,0)+1
    return result,outside


def verify(directory):
    run=load(directory/'run.json');manifest=load(directory/'manifest.json')
    fixtures=load(directory/'fixtures.json')['cases']
    metrics=load(directory/'metrics.json');cases=load(directory/'cases.json');crossings=load(directory/'crossings.json')
    assert run['status']=='completed' and len(cases)==len(fixtures)==20
    assert cases==run['cases'] and metrics==run['metrics'] and crossings==run['crossings']
    assert manifest==run['manifest']
    for name,expected in manifest['artifact_sha256'].items():
        assert hashlib.sha256((directory/name).read_bytes()).hexdigest()==expected,name+' hash mismatch'
    assert hashlib.sha256((directory/'fixtures.json').read_bytes()).hexdigest()==manifest['fixture_sha256']
    rows=[json.loads(line) for line in (directory/'frames.jsonl').read_text().splitlines()]
    frames=[r for r in rows if r['type']=='frame']
    publications={r['render_token']:r for r in rows if r['type']=='publication'}
    acks=[r for r in rows if r['type']=='acknowledgement']
    assert len(frames)==180
    for ack in acks:
        published=publications[ack['render_token']]
        assert ack['received_monotonic']>=published['published_monotonic']
        assert ack['viewer_id']==manifest['selected_viewer_id']==published['viewer_id']
        for key in ['run_id','case_id','instance_id','session_id','frame_id','revision','active_cells','event_ids']:
            assert ack[key]==published[key],key+' ACK mismatch'
    confusion=Counter();error_total=0;pairs=0;noise_free_mismatches=0
    expected_crossings=[]
    for fixture,case in zip(fixtures,cases):
        cid=fixture['case_id'];assert cid==case['case_id']
        selected=sorted([f for f in frames if f['case_id']==cid],key=lambda f:f['frame_id'])
        assert [f['frame_id'] for f in selected]==list(range(9))
        previous=set();case_error=0;case_pairs=0;threshold=fixture['threshold']
        for expected,frame in zip(fixture['frames'],selected):
            assert frame['ground_truth']==expected['ground_truth']
            truth,outside=counts(expected['ground_truth'])
            assert truth==expected['reference_cells'] and outside==expected['reference_outside']
            observed,observed_outside=counts(frame['observed'])
            assert frame['outside']==observed_outside and frame['invalid']==0
            assert {cell['id'] for cell in frame['cells']}==set(observed)
            for cell in frame['cells']:
                cell_id=cell['id'];assert cell['occupancy']==observed[cell_id]
                assert cell['density']==observed[cell_id]
                assert cell['exceeded']==(observed[cell_id]>=threshold)
            for cell_id in set(observed)|set(truth):
                delta=abs(observed.get(cell_id,0)-truth.get(cell_id,0))
                error_total+=delta;case_error+=delta;pairs+=1;case_pairs+=1
                if fixture['noise']['distribution']=='none' and delta:
                    noise_free_mismatches+=1
            active={c for c,n in truth.items() if n>=threshold}
            if frame['frame_id']:
                for cell_id in sorted(active-previous):
                    expected_crossings.append((cid,cell_id,frame['frame_id']))
            previous=active
        truth_label='Congested' if any(n>=threshold for n in truth.values()) else 'Normal'
        label='Congested' if any(n>=threshold for n in observed.values()) else 'Normal'
        item=('T' if label==truth_label else 'F')+('P' if label=='Congested' else 'N')
        assert case['reference_class']==truth_label and case['observed_class']==label and case['confusion']==item
        assert case['observed_cells']==observed and case['observed_outside']==observed_outside
        assert case['density_pairs']==case_pairs and isclose(case['density_mae'],case_error/case_pairs,abs_tol=1e-12)
        confusion[item]+=1
    assert [(c['case_id'],c['cell'],c['frame_id']) for c in crossings]==expected_crossings
    outcomes=Counter();latencies=[]
    for crossing in crossings:
        source=next(f for f in frames if f['case_id']==crossing['case_id'] and f['frame_id']==crossing['frame_id'])
        origin=source['received_monotonic'];assert crossing['origin_received_monotonic']==origin
        if crossing['latency_s'] is not None:
            matching=[a for a in acks if a['case_id']==crossing['case_id'] and crossing['event_id'] in a['event_ids'] and crossing['cell'] in a['active_cells'] and a['received_monotonic']>=origin]
            assert matching
            latency=min(a['received_monotonic'] for a in matching)-origin
            assert isclose(latency,crossing['latency_s'],abs_tol=1e-12)
            assert crossing['outcome']==('within_2s' if latency<=2 else 'late')
            latencies.append(latency)
        else:
            assert crossing['outcome']=='missing'
        outcomes[crossing['outcome']]+=1
    for key in ['TP','FP','TN','FN']:
        assert metrics[key]==confusion[key]
    assert metrics['case_count']==20 and metrics['normal_count']==metrics['congested_count']==10
    assert metrics['accuracy']==(confusion['TP']+confusion['TN'])/20
    assert metrics['recall']==confusion['TP']/10 and metrics['false_alert_rate']==confusion['FP']/10
    assert metrics['density_pairs']==pairs and isclose(metrics['density_mae'],error_total/pairs,abs_tol=1e-12)
    assert metrics['noise_free_mismatches']==noise_free_mismatches==0
    assert metrics['crossings_total']==len(expected_crossings)==10
    assert metrics['alerts_within_2s']==outcomes['within_2s'] and metrics['alerts_late']==outcomes['late'] and metrics['alerts_missing']==outcomes['missing']
    assert metrics['alert_success_rate']==outcomes['within_2s']/10
    assert metrics['classification_target_met']==(metrics['accuracy']>=.9)
    assert metrics['latency_target_met']==(metrics['alert_success_rate']>=.9)
    assert metrics['latency_samples']==len(latencies)
    print(json.dumps({'verified_run':run['run_id'],'frames':len(frames),'density_pairs':pairs,'metrics':metrics},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_directory',type=Path)
    verify(parser.parse_args().run_directory)
