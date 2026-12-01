import math
import json

def match_entities(v1_entities, v2_entities):
    DIST_THRESHOLD = 10
    SIZE_TOLERANCE = 0.2

    def get_dist(p1, p2):
        return math.sqrt((p1[0] - p2[0])**2 + (p1[1] - p2[1])**2)

    def get_midpoint(line):
        return ((line['x1'] + line['x2']) / 2, (line['y1'] + line['y2']) / 2)

    def get_length(line):
        return math.sqrt((line['x2'] - line['x1'])**2 + (line['y2'] - line['y1'])**2)

    def get_relative_diff(val1, val2):
        max_val = max(val1, val2)
        if max_val == 0:
            return 0.0 if val1 == val2 else 1.0
        return abs(val1 - val2) / max_val

    results = []
    used_v2_ids = set()

    for e1 in v1_entities:
        best_match = None
        min_score = float('inf')

        for e2 in v2_entities:
            if e2['id'] in used_v2_ids or e1['type'] != e2['type']:
                continue

            distance = 0.0
            size_diff = 0.0

            if e1['type'] == 'circle':
                distance = get_dist((e1['x'], e1['y']), (e2['x'], e2['y']))
                size_diff = get_relative_diff(e1['r'], e2['r'])
            elif e1['type'] == 'line':
                distance = get_dist(get_midpoint(e1), get_midpoint(e2))
                size_diff = get_relative_diff(get_length(e1), get_length(e2))

            if distance < DIST_THRESHOLD and size_diff < SIZE_TOLERANCE:
                score = distance + size_diff
                if score < min_score:
                    min_score = score
                    best_match = e2

        if best_match:
            used_v2_ids.add(best_match['id'])
            results.append({"v1_id": e1['id'], "v2_id": best_match['id'], "status": "matched"})
        else:
            results.append({"v1_id": e1['id'], "v2_id": None, "status": "removed"})

    for e2 in v2_entities:
        if e2['id'] not in used_v2_ids:
            results.append({"v1_id": None, "v2_id": e2['id'], "status": "added"})

    return results

def compare_entities(v1_entities, v2_entities, matches):
    def get_line_length(line):
        return math.sqrt((line['x2'] - line['x1'])**2 + (line['y2'] - line['y1'])**2)

    v1_map = {e['id']: e for e in v1_entities}
    v2_map = {e['id']: e for e in v2_entities}
    
    results = []

    for m in matches:
        v1_id = m['v1_id']
        v2_id = m['v2_id']
        status = m['status']

        if status == 'matched':
            e1 = v1_map[v1_id]
            e2 = v2_map[v2_id]
            modified = False
            details = {}
            
            # Geometry
            if e1['type'] == 'circle':
                if not math.isclose(e1['r'], e2['r'], rel_tol=1e-9):
                    modified = True
                    details['r'] = {'from': e1['r'], 'to': e2['r']}
            elif e1['type'] == 'line':
                l1 = get_line_length(e1)
                l2 = get_line_length(e2)
                if not math.isclose(l1, l2, rel_tol=1e-9):
                    modified = True
                    details['length'] = {'from': l1, 'to': l2}

            # Tolerance
            t1 = e1.get('tolerance')
            t2 = e2.get('tolerance')
            if t1 is not None and t2 is not None:
                if not math.isclose(t1, t2, rel_tol=1e-3):
                    modified = True
                    details['tolerance'] = {'from': t1, 'to': t2}
            
            if modified:
                results.append({
                    "type": e1['type'],
                    "v1_id": v1_id,
                    "v2_id": v2_id,
                    "change": "modified",
                    "details": details
                })

        elif status == 'removed':
            e1 = v1_map[v1_id]
            results.append({
                "type": e1['type'], "v1_id": v1_id, "v2_id": None, "change": "removed"
            })

        elif status == 'added':
            e2 = v2_map[v2_id]
            results.append({
                "type": e2['type'], "v1_id": None, "v2_id": v2_id, "change": "added"
            })

    return results

def generate_semantic_changes(diff_results):
    output = []
    BIG_CHANGE_THRESHOLD = 0.1

    for diff in diff_results:
        change_type = diff['change']
        entity_type = diff['type']
        message = ""
        severity = "low"

        if change_type == 'modified':
            details = diff.get('details', {})
            prop_name = 'r' if entity_type == 'circle' else 'length'
            vals = details.get(prop_name)
            
            if vals:
                v1, v2 = vals['from'], vals['to']
                direction = "increased" if v2 > v1 else "decreased"
                if entity_type == 'circle':
                    message = f"Circle radius {direction} from {v1:.2f} to {v2:.2f}"
                else:
                    message = f"Line length {direction} from {v1:.2f} to {v2:.2f}"
                
                max_v = max(v1, v2)
                if max_v > 0 and (abs(v2 - v1) / max_v) > BIG_CHANGE_THRESHOLD:
                    severity = "medium"

            # Tolerance extension
            tol = details.get('tolerance')
            if tol:
                t1, t2 = tol['from'], tol['to']
                action = "tightened" if t2 < t1 else "loosened"
                tol_msg = f"Tolerance {action} from ±{t1} to ±{t2}"
                if message:
                    message = f"{message} and {tol_msg.lower()}"
                else:
                    message = tol_msg
                severity = "medium" # Tolerance changes are critical

        elif change_type == 'added':
            message = f"New {entity_type} added"
            severity = "medium"
        elif change_type == 'removed':
            message = f"{entity_type.capitalize()} removed"
            severity = "high"

        if message:
            output.append({"message": message, "severity": severity})

    return output

if __name__ == "__main__":
    v1 = [
        {"id": 1, "type": "circle", "x": 100, "y": 100, "r": 10, "tolerance": 0.2},
        {"id": 2, "type": "line", "x1": 0, "y1": 0, "x2": 10, "y2": 10, "tolerance": 0.5}
    ]
    v2 = [
        {"id": 3, "type": "circle", "x": 100, "y": 100, "r": 10, "tolerance": 0.1}, # Only tol change
        {"id": 4, "type": "line", "x1": 0, "y1": 0, "x2": 12, "y2": 12, "tolerance": 0.3} # Geo + Tol change
    ]

    matches = match_entities(v1, v2)
    diffs = compare_entities(v1, v2, matches)
    semantic = generate_semantic_changes(diffs)
    print(json.dumps(semantic, indent=2))
