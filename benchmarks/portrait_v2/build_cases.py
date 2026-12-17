"""Build the fixed regression case list from ground truth (never from engine output), then attach each engine's result.

  python -m benchmarks.portrait_v2.build_cases OCHUMAN_DIR 300W_DIR OCHUMAN_TEST_RESULT.json 300W_RESULT.json OUT.json
Cases come from the held-out OCHuman test slice, the 300W test set and six openly licensed photos. Images are not
stored in Git; each case names its dataset file or source URL.
"""
import json
from pathlib import Path
import sys

import numpy as np

from .eval_300w import read_pts
from .eval_ochuman import load, view_of

PER_CATEGORY = 4
PHOTOS = (
    ('cosplay-white-wig', ['cosplay', 'wig', 'special_costume', 'full_body', 'complex_background', 'far_bystanders'],
     'https://commons.wikimedia.org/wiki/File:Cosplayer_with_white_hair_at_NJ_ComicDawn.jpg', 'Leiem, CC BY-SA 4.0'),
    ('cosplay-blue-elf', ['cosplay', 'wig', 'special_costume', 'half_body', 'face_paint_and_mask', 'far_bystanders'],
     'https://commons.wikimedia.org/wiki/File:Blue_Elf_-_Flickr_-_SoulStealer.co.uk.jpg', 'Martin SoulStealer, CC BY 2.0'),
    ('cosplay-pink-ornament', ['cosplay', 'wig', 'special_costume', 'complex_background'],
     'https://commons.wikimedia.org/wiki/File:Cosplay_with_pink_hair_at_15th_CD_(1).jpg', 'Leiem, CC BY-SA 4.0'),
    ('glasses', ['glasses', 'half_body'], 'https://commons.wikimedia.org/wiki/File:Glasses_Woman.jpg', 'alexisnyal, CC BY 2.0'),
    ('glasses-smile', ['glasses', 'smile', 'half_body', 'complex_background'],
     'https://commons.wikimedia.org/wiki/File:Smiling_young_woman_wearing_glasses.jpg', 'Alex Neman, CC BY-SA 4.0'),
    ('demo_source', ['frontal_face', 'half_body', 'special_costume'], 'tone_relay/assets/demo_source.jpg (bundled)', 'NASA, public domain'),
)
REQUIRED = ('frontal_face', 'profile_face', 'looking_up', 'looking_down', 'occlusion', 'glasses', 'smile', 'eyes_closed', 'half_body',
            'full_body', 'seated', 'crossed_legs', 'side_body', 'hand_on_hip', 'multi_person', 'far', 'cosplay', 'wig',
            'special_costume', 'high_resolution', 'complex_background')


def body_tags(kp, box, people_in_photo):
    tags = ['occlusion']                                   # every OCHuman person is selected for heavy occlusion
    seen = kp[:, 2] > 0
    if view_of(kp) == 'side':
        tags.append('side_body')
    if seen[[15, 16]].all() and seen[[5, 6]].all():
        tags.append('full_body')
    if seen[[5, 6]].all() and not seen[[13, 14]].any():
        tags.append('half_body')
    if people_in_photo >= 3:
        tags.append('multi_person')
    if box[3] < 250:
        tags.append('far')
    if seen[[5, 6, 11, 12]].all():
        length = np.linalg.norm(kp[[5, 6], :2].mean(0) - kp[[11, 12], :2].mean(0))
        for hip, knee, ankle in ((11, 13, 15), (12, 14, 16)):
            if seen[[hip, knee, ankle]].all():
                thigh = kp[knee, :2] - kp[hip, :2]
                calf = np.linalg.norm(kp[ankle, :2] - kp[knee, :2])
                if abs(thigh[0]) > 1.2 * abs(thigh[1]) or np.linalg.norm(thigh) < .62 * calf:
                    tags.append('seated')
        for wrist, hip, elbow in ((9, 11, 7), (10, 12, 8)):
            if seen[[wrist, hip, elbow]].all() and np.linalg.norm(kp[wrist, :2] - kp[hip, :2]) < .18 * length \
                    and np.linalg.norm(kp[elbow, :2] - kp[hip, :2]) > .35 * length:
                tags.append('hand_on_hip')
        if seen[[11, 12, 13, 14, 15, 16]].all():
            def side(p, q, r):
                return np.sign((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]))
            for a, b in ((11, 13), (13, 15)):
                for c, d in ((12, 14), (14, 16)):
                    p, q, r, s = kp[a, :2], kp[b, :2], kp[c, :2], kp[d, :2]
                    if side(p, q, r) != side(p, q, s) and side(r, s, p) != side(r, s, q):
                        tags.append('crossed_legs')
    return sorted(set(tags))


def face_tags(t, record):
    tags = []
    inter = np.linalg.norm(t[36] - t[45])
    turn = record['turn']
    tags.append('frontal_face' if turn < .25 else 'profile_face' if turn >= .5 else 'turned_face')
    if inter < 60:
        tags.append('small_face')
    for eye in (slice(36, 42), slice(42, 48)):
        e = t[eye]
        if (np.linalg.norm(e[1] - e[5]) + np.linalg.norm(e[2] - e[4])) / (2 * np.linalg.norm(e[0] - e[3])) < .12:
            tags.append('eyes_closed')
    width = np.linalg.norm(t[48] - t[54])
    if np.linalg.norm(t[62] - t[66]) / width > .20:
        tags.append('mouth_open')
    if width / inter > .62 and (t[[48, 54], 1].mean() < t[[51, 57], 1].mean()):
        tags.append('smile')
    # Pitch from the nose-tip position between the eye line and the chin (approximate; no head-pose ground truth).
    eyes = (t[36:42].mean(0) + t[42:48].mean(0)) / 2
    ratio = np.linalg.norm(t[30] - eyes) / max(1e-5, np.linalg.norm(t[8] - eyes))
    if ratio < .30:
        tags.append('looking_up')
    elif ratio > .46:
        tags.append('looking_down')
    return sorted(set(tags))


def main(ochuman_dir, w300_dir, ochuman_result, w300_result, out):
    cases, counts = [], {}

    def take(case):
        fresh = [t for t in case['categories'] if counts.get(t, 0) < PER_CATEGORY]
        if not fresh:
            return
        for t in case['categories']:
            counts[t] = counts.get(t, 0) + 1
        cases.append(case)

    for name, tags, url, credit in PHOTOS:
        take({'id': name, 'dataset': 'open-licence photo', 'source': url, 'credit': credit, 'categories': tags})
    result = json.loads(Path(ochuman_result).read_text())
    by_person = {(r['image'], r['person']): r for r in result['records']}
    images, people = load(ochuman_dir, 'test')
    used = {r['image'] for r in result['records']}
    for image_id in sorted(people):
        info = images[image_id]
        if info['file_name'] not in used:
            continue
        for person in people[image_id]:
            record = by_person.get((info['file_name'], person['id']))
            if record is None:
                continue
            case = {'id': f'ochuman-{info["file_name"][:-4]}-{person["id"]}', 'dataset': 'OCHuman test', 'file': info['file_name'],
                    'person': person['id'], 'box': [float(v) for v in person['box']],
                    'categories': body_tags(person['kp'], person['box'], len(people[image_id])),
                    'baseline': {name: ({'oks': round(record[name]['oks'], 3), 'mask_iou': round(record[name].get('iou', 0), 3),
                                         'chest': 'declined: ' + record[name]['chest_declined'][0] if record[name].get('chest_declined')
                                         else ('ok' if record[name].get('chest_ok') else record[name].get('chest_why', 'not judged'))}
                                        if name in record else 'person not found') for name in ('legacy', 'v2')}}
            take(case)
    faces = json.loads(Path(w300_result).read_text())
    for record in sorted(faces['records'], key=lambda r: r['file']):
        truth = read_pts(Path(w300_dir) / (record['file'] + '.pts'))
        case = {'id': '300w-' + record['file'].replace('/', '-'), 'dataset': '300W test', 'file': record['file'] + '.png',
                'categories': face_tags(truth, record),
                'baseline': {name: ({'nme': round(record[name + '_mesh'], 4)} if name + '_mesh' in record else 'face not found')
                             for name in ('legacy', 'v2')}}
        take(case)
    missing = [c for c in REQUIRED if not counts.get(c)]
    summary = {'cases': len(cases), 'per_category': dict(sorted(counts.items())), 'required_but_missing': missing,
               'note': 'Categories are derived from ground-truth annotations or from the known content of the six licensed photos. '
                       'looking_up/looking_down/smile are annotation heuristics. No real high-resolution portrait is included yet.'}
    Path(out).write_text(json.dumps({'summary': summary, 'cases': cases}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main(*sys.argv[1:6])
