"""Eight drives. Pure transitions on caller-owned state, in units of one hour."""
import math
DRIVES = ['attachment', 'curiosity', 'reflection', 'duty', 'social', 'fatigue', 'libido', 'stress']
RISE_PER_HOUR = {'attachment': 0.6, 'curiosity': 0.1, 'reflection': 0.02, 'duty': 0.0, 'social': 0.02, 'fatigue': -0.12, 'libido': 0.18, 'stress': -0.05}
REFRACTORY_TICKS = 2
DEFAULT_INTENT_THRESHOLD = 0.75
FATIGUE_GATE = 0.72
SATISFY_FALL = {'main': 0.35, 'related': 0.85}
RELATED = {'attachment': ['libido'], 'curiosity': ['reflection'], 'reflection': ['stress'], 'duty': ['stress'], 'social': ['curiosity'], 'libido': ['attachment'], 'stress': [], 'fatigue': []}

def default_state() -> dict:
    return {'drives': {k: 0.25 if k == 'attachment' else 0.1 for k in DRIVES}, 'tick': 0, 'thoughts': [], 'last_satisfied': {}, 'gates': {'DESIRE_DRIVEN': True, 'DESIRE_COUPLING': False, 'DESIRE_BASELINE_DRIFT': False, 'HEARTBEAT_AUTONOMY': False, 'DESIRE_SELF_DRIVE': False, 'SOCIAL_ENABLED': False}}


def _gain(value: float, delta: float) -> float:
    if delta <= 0:
        return max(0.0, value + delta)
    return min(1.0, value + delta * math.sqrt(max(0.0, 1.0 - value)))


def tick_time(state: dict, idle_hours: float) -> dict:
    d = state['drives']
    for k, rate in RISE_PER_HOUR.items():
        d[k] = round(_gain(d[k], rate * idle_hours), 4)
    if state['gates'].get('DESIRE_SELF_DRIVE'):
        floor = min(CURIOSITY_FLOOR_CAP, state.get('curiosity_floor', 0.0) + CURIOSITY_FLOOR_RISE * idle_hours)
        state['curiosity_floor'] = round(floor, 4)
        d['curiosity'] = round(max(d['curiosity'], floor), 4)
    state = tick_coupling(state, idle_hours)
    _drift_apply(state)
    state['tick'] += 1
    return state


def pulse(state: dict, kind: str, delta: float=0.15) -> dict:
    d = state['drives']
    if kind == 'chat':
        d['attachment'] = round(d['attachment'] * 0.35, 4)
        d['social'] = round(d['social'] * 0.9, 4)
        _drift_feed(state)
    elif kind in d:
        d[kind] = round(_gain(d[kind], delta), 4)
    return state

COUPLING = [('libido', 'attachment', 0.03), ('attachment', 'libido', 0.015), ('stress', 'curiosity', -0.04), ('stress', 'libido', -0.04), ('fatigue', 'curiosity', -0.03), ('curiosity', 'reflection', 0.03)]
COUPLING_SOURCE_GATE = 0.4

def tick_coupling(state: dict, idle_hours: float) -> dict:
    if not state['gates'].get('DESIRE_COUPLING'):
        return state
    d = state['drives']
    deltas: dict[str, float] = {}
    for src, dst, rate in COUPLING:
        v = d.get(src, 0.0)
        if v < COUPLING_SOURCE_GATE:
            continue
        deltas[dst] = deltas.get(dst, 0.0) + rate * (v - COUPLING_SOURCE_GATE) / (1 - COUPLING_SOURCE_GATE) * idle_hours
    for k, dv in deltas.items():
        d[k] = round(_gain(d[k], dv), 4)
    return state

ATTACH_FLOOR_CAP = 0.35
ATTACH_FLOOR_RISE = 0.0015

def _drift_feed(state: dict) -> None:
    if not state['gates'].get('DESIRE_BASELINE_DRIFT'):
        return
    floor = min(ATTACH_FLOOR_CAP, state.get('attach_floor', 0.0) + ATTACH_FLOOR_RISE)
    state['attach_floor'] = round(floor, 4)


def _drift_apply(state: dict) -> None:
    if not state['gates'].get('DESIRE_BASELINE_DRIFT'):
        return
    floor = state.get('attach_floor', 0.0)
    d = state['drives']
    if d['attachment'] < floor:
        d['attachment'] = round(floor, 4)

CURIOSITY_FLOOR_CAP = 0.3
CURIOSITY_FLOOR_RISE = 0.004

def satisfy(state: dict, drive_key: str) -> dict:
    d = state['drives']
    if drive_key == 'curiosity' and 'curiosity_floor' in state:
        state['curiosity_floor'] = round(state['curiosity_floor'] * 0.5, 4)
    if drive_key in d:
        d[drive_key] = round(d[drive_key] * SATISFY_FALL['main'], 4)
        for rk in RELATED.get(drive_key, []):
            d[rk] = round(d[rk] * SATISFY_FALL['related'], 4)
        state['last_satisfied'][drive_key] = state['tick']
    return state


def work_fatigue(state: dict, worked: bool) -> dict:
    d = state['drives']
    d['fatigue'] = round(min(1.0, d['fatigue'] + 0.15), 4) if worked else round(max(0.0, d['fatigue'] - 0.2), 4)
    return state

LABELS = dict(zip(DRIVES, ('想念','好奇','沉淀','责任','社交','疲劳','亲密','压力')))


def initial():
    state = default_state()
    state['gates'].update(DESIRE_COUPLING=True, DESIRE_SELF_DRIVE=True, DESIRE_BASELINE_DRIFT=True)
    return state


def advance(state, start, end):
    """Advance by half hours. Active conversation pauses attachment for 15 minutes."""
    cursor = max(start, end-6*3600)
    while cursor < end:
        stop = min(cursor+1800,end)
        previous = state['drives']['attachment']
        tick_time(state,(stop-cursor)/3600)
        idle = max(0,stop-max(cursor,state.get('resume',0)))
        if idle < stop-cursor:
            state['drives']['attachment'] = round(_gain(previous,RISE_PER_HOUR['attachment']*idle/3600),4)
        cursor = stop


def interact(state, instant, feedback, chat):
    if chat:
        previous = state['drives']['attachment']
        pulse(state,'chat')
        state['drives']['attachment'] = previous
        state['resume'] = instant+900
    if feedback.get('pulse'):
        pulse(state,feedback['pulse'],0.12)
    if feedback.get('satisfied'):
        satisfy(state,feedback['satisfied'])
    if 'worked' in feedback:
        work_fatigue(state,feedback['worked'])


def snapshot(state, plans, day):
    from datetime import date
    values = dict(state['drives'])
    # Only live plans contribute. Completing the last plan removes its urgency immediately.
    duty = .10
    for p in plans:
        if p['due']:
            left = (date.fromisoformat(p['due'])-day).days
            if left < 0:
                duty = max(duty,min(.96,.84-.025*left))
            elif left <= 3:
                duty = max(duty,(.84,.71,.58,.45)[left])
        elif (day-date.fromisoformat(p['stamp'][:10])).days>=7:
            duty = max(duty,.35)
    values['duty'] = duty
    eligible = [k for k in values if k!='fatigue' and values[k]>=DEFAULT_INTENT_THRESHOLD]
    focus = max(eligible,key=values.get,default=None)
    if values['fatigue']>=FATIGUE_GATE:
        focus = 'fatigue'
    return dict(values={LABELS[k]:round(values[k]*100,1) for k in DRIVES},
                focus=LABELS.get(focus,'随心'))


def heartbeat_minutes(snapshot):
    """Use the strongest active drive. Fatigue and stress call for a longer rest."""
    values=snapshot['values']
    if (values[LABELS['fatigue']]>=100*FATIGUE_GATE or
            values[LABELS['stress']]>=100*DEFAULT_INTENT_THRESHOLD):
        return 60
    peak=max(values[LABELS[k]] for k in DRIVES if k not in ('fatigue','stress'))
    # From the resting baseline to the intent threshold, in five-minute steps.
    fraction=(peak-25)/(100*DEFAULT_INTENT_THRESHOLD-25)
    return 60-5*round(6*max(0,min(1,fraction)))
