"""Semantic layout of the 478-point MediaPipe Face Mesh V2 topology.

'left'/'right' are the subject's own sides (subject-left appears on the image right in a frontal photo).
Each entry is measured from mesh points only. Parts the mesh does not cover (hairline, head top, ears, neck)
are produced elsewhere from parsing and pose and carry their own source and confidence.
"""
OVAL = (10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152,
        148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109)
LIPS_OUTER = (61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146)
LIPS_INNER = (78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95)
UPPER_LIP = (61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 308, 415, 310, 311, 312, 13, 82, 81, 80, 191, 78)
LOWER_LIP = (61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95, 78)
EYE = {'right': (33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7),
       'left': (263, 466, 388, 387, 386, 385, 384, 398, 362, 382, 381, 380, 374, 373, 390, 249)}
UPPER_LID = {'right': (33, 246, 161, 160, 159, 158, 157, 173, 133), 'left': (263, 466, 388, 387, 386, 385, 384, 398, 362)}
LOWER_LID = {'right': (33, 7, 163, 144, 145, 153, 154, 155, 133), 'left': (263, 249, 390, 373, 374, 380, 381, 382, 362)}
BROW = {'right': (70, 63, 105, 66, 107, 55, 65, 52, 53, 46), 'left': (300, 293, 334, 296, 336, 285, 295, 282, 283, 276)}
IRIS = {'right': (468, 469, 470, 471, 472), 'left': (473, 474, 475, 476, 477)}
UNDER_EYE = {'right': (130, 25, 110, 24, 23, 22, 26, 112, 243, 233, 232, 231, 230, 229, 228, 31, 226),
             'left': (359, 255, 339, 254, 253, 252, 256, 341, 463, 453, 452, 451, 450, 449, 448, 261, 446)}
EYE_BAG = {'right': (226, 31, 228, 229, 230, 231, 232, 233, 244, 128, 121, 120, 119, 118, 117, 111, 35),
           'left': (446, 261, 448, 449, 450, 451, 452, 453, 464, 357, 350, 349, 348, 347, 346, 340, 265)}
NOSE = (168, 193, 245, 188, 174, 217, 126, 142, 129, 98, 97, 2, 326, 327, 358, 371, 355, 437, 399, 412, 465, 417)
NOSE_BRIDGE = (168, 6, 197, 195, 5, 4)
NOSE_TIP = (4, 1, 19, 94, 2)
NOSTRIL = {'right': (79, 166, 59, 75, 60, 20, 238), 'left': (309, 392, 289, 305, 290, 250, 458)}
NASOLABIAL = {'right': (129, 203, 206, 216, 212), 'left': (358, 423, 426, 436, 432)}
PHILTRUM = (164, 167, 37, 0, 267, 393)
JAWLINE = (234, 93, 132, 58, 172, 136, 150, 149, 176, 148, 152, 377, 400, 378, 379, 365, 397, 288, 361, 323, 454)
CHEEK = {'right': (116, 123, 147, 213, 192, 214, 212, 216, 206, 203, 36, 101, 119, 118, 117, 111),
         'left': (345, 352, 376, 433, 416, 434, 432, 436, 426, 423, 266, 330, 348, 347, 346, 340)}
FOREHEAD = (10, 338, 297, 332, 284, 251, 301, 300, 293, 334, 296, 336, 9, 107, 66, 105, 63, 70, 71, 21, 54, 103, 67, 109)
MIDLINE = (10, 151, 9, 8, 168, 6, 197, 195, 5, 4, 1, 2, 164, 0, 13, 14, 17, 18, 200, 199, 175, 152)

# Named control points. `pair` names the mirrored counterpart for linked left/right editing.
POINTS = {
    'forehead_top': 10, 'forehead_center': 151, 'glabella': 9, 'nasion': 168, 'nose_bridge': 197,
    'nose_tip': 4, 'nose_apex': 1, 'subnasale': 2, 'columella': 94, 'philtrum': 164,
    'lip_top': 0, 'lip_center_upper': 13, 'lip_center_lower': 14, 'lip_bottom': 17, 'chin_crease': 18,
    'chin': 152, 'chin_front': 199,
    'right_temple': 54, 'left_temple': 284, 'right_temple_low': 21, 'left_temple_low': 251,
    'right_cheekbone': 116, 'left_cheekbone': 345, 'right_face_side': 234, 'left_face_side': 454,
    'right_cheek': 50, 'left_cheek': 280, 'right_apple': 101, 'left_apple': 330,
    'right_jaw_angle': 58, 'left_jaw_angle': 288, 'right_jaw': 172, 'left_jaw': 397,
    'right_jaw_low': 150, 'left_jaw_low': 379, 'right_chin_side': 148, 'left_chin_side': 377,
    'right_brow_head': 107, 'left_brow_head': 336, 'right_brow_peak': 105, 'left_brow_peak': 334,
    'right_brow_tail': 70, 'left_brow_tail': 300, 'right_brow_low_head': 55, 'left_brow_low_head': 285,
    'right_brow_low_tail': 46, 'left_brow_low_tail': 276,
    'right_eye_outer': 33, 'left_eye_outer': 263, 'right_eye_inner': 133, 'left_eye_inner': 362,
    'right_eye_top': 159, 'left_eye_top': 386, 'right_eye_bottom': 145, 'left_eye_bottom': 374,
    'right_iris': 468, 'left_iris': 473,
    'right_ala': 129, 'left_ala': 358, 'right_ala_base': 98, 'left_ala_base': 327,
    'right_nostril': 79, 'left_nostril': 309,
    'right_mouth_corner': 61, 'left_mouth_corner': 291, 'right_lip_peak': 37, 'left_lip_peak': 267,
}
# Control points shown for each tool in the simple (non-advanced) overlay.
GROUPS = {
    'face_shape': ('forehead_top', 'right_temple', 'left_temple', 'right_cheekbone', 'left_cheekbone',
                   'right_face_side', 'left_face_side', 'right_jaw_angle', 'left_jaw_angle', 'right_jaw_low',
                   'left_jaw_low', 'chin'),
    'brows': ('right_brow_head', 'right_brow_peak', 'right_brow_tail', 'left_brow_head', 'left_brow_peak',
              'left_brow_tail', 'right_brow_low_head', 'left_brow_low_head', 'right_brow_low_tail', 'left_brow_low_tail'),
    'eyes': ('right_eye_outer', 'right_eye_inner', 'right_eye_top', 'right_eye_bottom', 'right_iris',
             'left_eye_outer', 'left_eye_inner', 'left_eye_top', 'left_eye_bottom', 'left_iris'),
    'nose': ('nasion', 'nose_bridge', 'nose_tip', 'subnasale', 'right_ala', 'left_ala', 'right_nostril', 'left_nostril'),
    'mouth': ('right_mouth_corner', 'left_mouth_corner', 'right_lip_peak', 'left_lip_peak', 'lip_top',
              'lip_center_upper', 'lip_center_lower', 'lip_bottom', 'philtrum'),
}


def mirror(name):
    if name.startswith('left_'):
        return 'right_' + name[5:]
    if name.startswith('right_'):
        return 'left_' + name[6:]
    return None


# iBUG-68 (as produced by RTMW's face block) -> nearest mesh vertex, for cross-model agreement only.
IBUG_CHECK = {36: 33, 39: 133, 42: 362, 45: 263, 30: 4, 48: 61, 54: 291, 8: 152, 27: 168, 33: 2}
