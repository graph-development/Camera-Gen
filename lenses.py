"""The built-in lens looks and the camera bodies (sensor sizes).

A look is only numbers: camera optics plus the lens character settings.
Character values are 0..1 (distortion and warmth are -1..1).
"""

FAMILIES = (
    ('CLEAN', "Clean Primes", "Sharp modern primes with almost no character", 'CAMERA_DATA'),
    ('PORTRAIT', "Portrait", "Long lenses, wide apertures, soft backgrounds", 'USER'),
    ('CINE', "Cinema", "Cine primes and zooms on Super 35", 'SEQUENCE'),
    ('ANAMORPHIC', "Anamorphic", "Oval bokeh and horizontal streaks", 'SEQ_STRIP_DUPLICATE'),
    ('VINTAGE', "Vintage", "Old glass: glow, fall-off and warm tones", 'TIME'),
    ('DREAMY', "Dreamy", "Diffusion filters, halation and glow", 'LIGHT_SUN'),
    ('PRODUCT', "Product & Food", "Clean close-ups for products, jewelry, cosmetics and food", 'PACKAGE'),
    ('FILM', "Film Stock", "The color, glow and grain of real film", 'FILE_MOVIE'),
    ('WIDE', "Wide", "Wide angles and deep focus", 'VIEW_PERSPECTIVE'),
    ('FISHEYE', "Fisheye", "Real fisheye projection (Cycles)", 'MESH_UVSPHERE'),
    ('MACRO', "Macro", "Close-up lenses with very shallow focus", 'ZOOM_IN'),
    ('TOY', "Toy & Phone", "Cheap plastic lenses, phones and security cameras", 'GHOST_ENABLED'),
)

# id: (name, width mm, height mm)
SENSORS = {
    'FULL_FRAME': ("Full Frame", 36.0, 24.0),
    'SUPER35': ("Super 35", 24.89, 18.66),
    'APSC': ("APS-C", 23.6, 15.6),
    'MFT': ("Micro Four Thirds", 17.3, 13.0),
    'SUPER16': ("Super 16", 12.52, 7.41),
    'ONE_INCH': ("1 inch", 13.2, 8.8),
    'PHONE': ("Phone (1/1.3 in)", 9.8, 7.4),
    'ACTION': ("Action Cam (1/2.3 in)", 6.17, 4.55),
    'MEDIUM': ("Medium Format", 43.8, 32.9),
    'LARGE70': ("65 mm Large Format", 54.12, 25.58),
}

# everything a look can set, with its neutral value
OPTICS = {
    'focal': 50.0, 'fstop': 2.8, 'blades': 0, 'rotation': 0.0, 'ratio': 1.0,
    'sensor': 'FULL_FRAME', 'fisheye': 0.0,
}
CHARACTER = {
    'distortion': 0.0, 'ca': 0.0, 'vignette': 0.0, 'bloom': 0.0, 'halation': 0.0,
    'streaks': 0.0, 'softness': 0.0, 'warmth': 0.0, 'grain': 0.0,
    'streak_color': (0.35, 0.6, 1.0),
}
KEYS = tuple(OPTICS) + tuple(CHARACTER)

BLUE = (0.35, 0.6, 1.0)
AMBER = (1.0, 0.6, 0.25)
GOLD = (1.0, 0.8, 0.45)


def _look(id, name, family, desc="", **values):
    unknown = set(values) - set(KEYS)
    assert not unknown, unknown
    look = {'id': id, 'name': name, 'family': family, 'desc': desc}
    look.update(OPTICS)
    look.update(CHARACTER)
    look.update(values)
    return look


LOOKS = [
    # clean primes
    _look('clean_35', "Studio Prime 35", 'CLEAN', focal=35, fstop=2.0, blades=11, vignette=0.08),
    _look('clean_50', "Studio Prime 50", 'CLEAN', focal=50, fstop=1.8, blades=11, vignette=0.08),
    _look('clean_85', "Studio Prime 85", 'CLEAN', focal=85, fstop=1.8, blades=11, vignette=0.1),
    _look('clean_zoom', "Standard Zoom 24-70", 'CLEAN', focal=40, fstop=2.8, blades=9, distortion=0.08, vignette=0.12),
    # portrait
    _look('portrait_85', "Creamy 85", 'PORTRAIT', focal=85, fstop=1.2, blades=0, vignette=0.2, bloom=0.15, warmth=0.15),
    _look('portrait_105', "Soft 105", 'PORTRAIT', focal=105, fstop=1.4, blades=0, vignette=0.15, softness=0.25, bloom=0.2, warmth=0.1),
    _look('portrait_135', "Telephoto 135", 'PORTRAIT', focal=135, fstop=1.8, blades=9, vignette=0.12, bloom=0.1),
    _look('portrait_200', "Long Tele 200", 'PORTRAIT', focal=200, fstop=2.0, blades=9, vignette=0.08, ca=0.1),
    _look('portrait_medium', "Medium Format 110", 'PORTRAIT', focal=110, fstop=2.0, blades=0, sensor='MEDIUM', vignette=0.12, bloom=0.08),
    # cinema
    _look('cine_25', "Cine Prime 25", 'CINE', focal=25, fstop=1.5, blades=12, sensor='SUPER35', vignette=0.2, bloom=0.12, halation=0.1, grain=0.15),
    _look('cine_50', "Cine Prime 50", 'CINE', focal=50, fstop=2.0, blades=12, sensor='SUPER35', vignette=0.18, bloom=0.12, halation=0.1, grain=0.15),
    _look('cine_zoom', "Cine Zoom 70", 'CINE', focal=70, fstop=2.8, blades=9, sensor='SUPER35', vignette=0.12, ca=0.15, grain=0.12),
    _look('cine_docu', "Documentary 24", 'CINE', focal=24, fstop=4.0, blades=7, sensor='SUPER35', distortion=0.12, vignette=0.15, grain=0.25),
    _look('cine_large', "Large Format 65", 'CINE', focal=65, fstop=2.0, blades=0, sensor='LARGE70', vignette=0.25, bloom=0.15, grain=0.1),
    _look('cine_18', "Cine Wide 18", 'CINE', focal=18, fstop=2.0, blades=12, sensor='SUPER35', distortion=0.08, vignette=0.25, bloom=0.1, grain=0.15),
    _look('cine_135', "Cine Tele 135", 'CINE', focal=135, fstop=2.0, blades=12, sensor='SUPER35', vignette=0.15, bloom=0.15, halation=0.12, grain=0.12),
    # anamorphic
    _look('ana_blue', "Blue Streak 40", 'ANAMORPHIC', focal=40, fstop=2.0, blades=0, ratio=2.0, sensor='SUPER35',
          distortion=0.18, ca=0.25, vignette=0.3, bloom=0.2, streaks=0.6, streak_color=BLUE, grain=0.15),
    _look('ana_amber', "Amber Streak 50", 'ANAMORPHIC', focal=50, fstop=2.3, blades=0, ratio=1.8, sensor='SUPER35',
          distortion=0.12, ca=0.2, vignette=0.28, bloom=0.25, streaks=0.5, streak_color=AMBER, warmth=0.2, grain=0.15),
    _look('ana_wide', "Wide Scope 32", 'ANAMORPHIC', focal=32, fstop=2.8, blades=0, ratio=2.0, sensor='SUPER35',
          distortion=0.3, ca=0.3, vignette=0.4, streaks=0.4, streak_color=BLUE, grain=0.12),
    _look('ana_scifi', "Sci-Fi 75", 'ANAMORPHIC', focal=75, fstop=2.0, blades=0, ratio=2.0, sensor='SUPER35',
          ca=0.15, vignette=0.25, bloom=0.3, streaks=0.9, streak_color=(0.3, 0.5, 1.0), warmth=-0.25),
    _look('ana_vintage', "Vintage Scope 50", 'ANAMORPHIC', focal=50, fstop=2.8, blades=0, ratio=2.0, sensor='SUPER35',
          distortion=0.22, ca=0.35, vignette=0.45, bloom=0.3, softness=0.35, streaks=0.35, streak_color=GOLD, warmth=0.3, grain=0.3),
    # vintage
    _look('vin_58', "Old Russian 58", 'VINTAGE', focal=58, fstop=2.0, blades=6, rotation=15, distortion=0.05,
          ca=0.35, vignette=0.45, bloom=0.3, softness=0.3, warmth=0.2, grain=0.3),
    _look('vin_faded', "Faded 50", 'VINTAGE', focal=50, fstop=1.8, blades=6, ca=0.25, vignette=0.35, softness=0.4,
          halation=0.2, warmth=0.3, grain=0.35),
    _look('vin_gold', "Golden 40", 'VINTAGE', focal=40, fstop=2.0, blades=8, ca=0.2, vignette=0.3, bloom=0.35,
          halation=0.3, warmth=0.45, grain=0.25),
    _look('vin_brass', "Brass 75", 'VINTAGE', focal=75, fstop=2.8, blades=5, rotation=36, ca=0.3, vignette=0.4,
          softness=0.25, warmth=0.25, grain=0.3),
    _look('vin_hazy', "Hazy 35", 'VINTAGE', focal=35, fstop=2.8, blades=6, distortion=0.1, ca=0.4, vignette=0.5,
          softness=0.55, bloom=0.25, warmth=0.15, grain=0.4),
    # dreamy
    _look('dream_mist', "Pro Mist 50", 'DREAMY', focal=50, fstop=2.0, blades=0, vignette=0.15, softness=0.6, bloom=0.45, halation=0.15),
    _look('dream_night', "Night Glow 35", 'DREAMY', focal=35, fstop=1.4, blades=0, vignette=0.3, bloom=0.7, halation=0.35, streaks=0.15, warmth=-0.1, grain=0.2),
    _look('dream_film', "Halation Film 40", 'DREAMY', focal=40, fstop=2.0, blades=9, vignette=0.25, bloom=0.2, halation=0.7, warmth=0.15, grain=0.45),
    _look('dream_star', "Star Filter 28", 'DREAMY', focal=28, fstop=4.0, blades=6, vignette=0.2, bloom=0.3, streaks=0.5, streak_color=(1.0, 1.0, 1.0)),
    _look('dream_morning', "Morning Haze 85", 'DREAMY', focal=85, fstop=2.0, blades=0, vignette=0.1, softness=0.5, bloom=0.55, halation=0.2, warmth=0.35),
    # product & food
    _look('prod_hero', "Product Hero 90", 'PRODUCT', focal=90, fstop=11.0, blades=9, vignette=0.05),
    _look('prod_jewel', "Jewelry 100", 'PRODUCT', focal=100, fstop=8.0, blades=6, vignette=0.12, bloom=0.2, streaks=0.2, streak_color=(1.0, 1.0, 1.0)),
    _look('prod_beauty', "Cosmetics 120", 'PRODUCT', focal=120, fstop=4.0, blades=0, sensor='MEDIUM', softness=0.2, bloom=0.2, warmth=0.08),
    _look('prod_table', "Table Top 60", 'PRODUCT', focal=60, fstop=5.6, blades=9, vignette=0.1),
    _look('prod_food', "Food 70", 'PRODUCT', focal=70, fstop=2.8, blades=9, vignette=0.15, bloom=0.12, warmth=0.22),
    # film stock
    _look('film_portrait', "Portrait Film 80", 'FILM', focal=80, fstop=2.8, blades=5, sensor='MEDIUM', vignette=0.12, halation=0.15, warmth=0.22, grain=0.22),
    _look('film_night', "Night Film 35", 'FILM', focal=35, fstop=1.4, blades=9, sensor='SUPER35', vignette=0.25, bloom=0.2, halation=0.6, warmth=-0.35, grain=0.4),
    _look('film_slide', "Slide Film 50", 'FILM', focal=50, fstop=4.0, blades=6, vignette=0.22, warmth=-0.08, grain=0.1),
    _look('film_16mm', "16 mm Camera", 'FILM', focal=16, fstop=2.8, blades=5, sensor='SUPER16', ca=0.15, vignette=0.3, softness=0.2,
          halation=0.25, warmth=0.12, grain=0.7),
    _look('film_home', "Home Movie", 'FILM', focal=13, fstop=2.8, blades=5, sensor='SUPER16', distortion=0.12, ca=0.35, vignette=0.65,
          softness=0.45, halation=0.4, warmth=0.45, grain=0.9),
    # wide
    _look('wide_14', "Ultra Wide 14", 'WIDE', focal=14, fstop=4.0, blades=9, distortion=0.15, ca=0.2, vignette=0.35),
    _look('wide_21', "Wide 21", 'WIDE', focal=21, fstop=2.8, blades=9, distortion=0.08, vignette=0.2),
    _look('wide_street', "Street 28", 'WIDE', focal=28, fstop=8.0, blades=7, vignette=0.2, grain=0.3),
    _look('wide_arch', "Architecture 17", 'WIDE', focal=17, fstop=11.0, blades=9, vignette=0.1),
    _look('wide_travel', "Travel 24", 'WIDE', focal=24, fstop=5.6, blades=9, distortion=0.05, vignette=0.12, warmth=0.1),
    # fisheye (Cycles only)
    _look('fish_diag', "Fisheye 15", 'FISHEYE', focal=15, fstop=5.6, blades=7, fisheye=180, ca=0.2, vignette=0.2),
    _look('fish_circle', "Circular 8", 'FISHEYE', focal=8, fstop=5.6, blades=7, fisheye=180, ca=0.25),
    _look('fish_action', "Action Cam", 'FISHEYE', focal=3.0, fstop=2.8, blades=0, fisheye=150, sensor='ACTION', ca=0.2, vignette=0.15, bloom=0.1),
    # macro
    _look('macro_100', "Macro 100", 'MACRO', focal=100, fstop=2.8, blades=9, vignette=0.1),
    _look('macro_60', "Macro 60", 'MACRO', focal=60, fstop=2.8, blades=7, vignette=0.12, ca=0.1),
    _look('macro_tilt', "Miniature 45", 'MACRO', focal=45, fstop=1.2, blades=0, vignette=0.2, bloom=0.1, warmth=0.1),
    # toy & phone
    _look('toy_plastic', "Plastic Toy 45", 'TOY', focal=45, fstop=8.0, blades=0, distortion=0.2, ca=0.6, vignette=0.75,
          softness=0.5, warmth=0.3, grain=0.5),
    _look('toy_pinhole', "Pinhole 30", 'TOY', focal=30, fstop=64.0, blades=0, vignette=0.85, softness=0.7, grain=0.6),
    _look('toy_phone', "Phone 26", 'TOY', focal=6.0, fstop=1.8, blades=0, sensor='PHONE', distortion=0.05, vignette=0.1),
    _look('toy_cctv', "Security Cam", 'TOY', focal=3.0, fstop=2.0, blades=0, sensor='ACTION', distortion=0.55, ca=0.3,
          vignette=0.4, softness=0.2, warmth=-0.4, grain=0.7),
    _look('toy_instant', "Instant Camera", 'TOY', focal=95, fstop=12.0, blades=0, sensor='MEDIUM', ca=0.2, vignette=0.5, softness=0.45,
          bloom=0.15, warmth=0.38, grain=0.25),
    _look('toy_webcam', "Webcam", 'TOY', focal=4.5, fstop=2.0, blades=0, sensor='ACTION', distortion=0.18, ca=0.2, vignette=0.2,
          softness=0.3, warmth=-0.15, grain=0.5),
]

DESCRIPTIONS = {
    'portrait_medium': 'Large sensor portrait lens: very soft background, natural face.',
    'cine_18': 'Wide cinema prime for rooms, landscapes and establishing shots.',
    'cine_135': 'Long cinema prime that pulls the background close and soft.',
    'ana_vintage': 'Old anamorphic glass: gold streaks, soft edges, warm and grainy.',
    'dream_morning': 'Bright, warm haze like early sunlight through a window.',
    'prod_hero': 'Everything sharp and straight. The safe choice for product shots.',
    'prod_jewel': 'Sharp close-up with thin light streaks on the bright points.',
    'prod_beauty': 'Smooth, soft light for cosmetics, bottles and skin.',
    'prod_table': 'Table-top lens: sharp product, gently soft background.',
    'prod_food': 'Warm and close with a soft background that makes food look fresh.',
    'film_portrait': 'Medium format portrait film: warm skin and fine grain.',
    'film_night': 'Cool night film with red glow around lamps.',
    'film_slide': 'Clean slide film with fine grain and slightly cool light.',
    'film_16mm': 'Handheld 16 mm film camera: visible grain and small red glow.',
    'film_home': 'Old family film: warm, dark corners, soft and very grainy.',
    'wide_travel': 'Natural wide lens for travel and landscapes, sharp from near to far.',
    'toy_instant': 'Instant photo: warm, soft and dark in the corners.',
    'toy_webcam': 'Video call camera: wide, a bit cool, soft and noisy.',
    'clean_35': 'Sharp, clean everyday prime with a light vignette.',
    'clean_50': 'Balanced lens with clean look, ideal for everyday shooting.',
    'clean_85': 'Clear and crisp image with soft vignette, perfect for portraits.',
    'clean_zoom': 'Versatile zoom lens with slight distortion and vignette.',
    'portrait_85': 'Warm and dreamy, great for soft portraits with bloom.',
    'portrait_105': 'Soft and glowing, perfect for dreamy portraits with warmth.',
    'portrait_135': 'Long, smooth portrait lens that melts the background away.',
    'portrait_200': 'Long telephoto that isolates the subject, with faint color fringes.',
    'cine_25': 'Cinematic and grainy, perfect for dramatic scenes with halation.',
    'cine_50': 'Rich and cinematic, ideal for storytelling with bloom.',
    'cine_zoom': 'Cinema zoom on Super 35 with light color fringes and grain.',
    'cine_docu': 'Run-and-gun documentary lens: deep focus, slight barrel, gritty grain.',
    'cine_large': 'Large format look with bloom and grain, cinematic depth.',
    'ana_blue': 'Classic anamorphic: oval bokeh, blue flares, fringes and grain.',
    'ana_amber': 'Warm anamorphic with amber streaks and oval bokeh.',
    'ana_wide': 'Wide anamorphic with distortion and streaks, cinematic scope.',
    'ana_scifi': 'Sci-fi anamorphic with bloom and streaks, futuristic look.',
    'vin_58': 'Old manual 58: glow, color fringes, warm tone and heavy vignette.',
    'vin_faded': 'Faded vintage look with softness and grain, nostalgic tone.',
    'vin_gold': 'Golden vintage glow with halation and warmth, classic feel.',
    'vin_brass': 'Brass vintage tone with softness, perfect for retro shots.',
    'vin_hazy': 'Hazy old wide lens: strong glow, fringes, soft corners and grain.',
    'dream_mist': 'Misty dreamy effect with bloom and halation, soft glow.',
    'dream_night': 'Nighttime dreamy look with bloom and streaks, glowing effect.',
    'dream_film': 'Filmic halation look with grain and warmth, nostalgic feel.',
    'dream_star': 'Star filter look: crossed streaks on every bright light.',
    'wide_14': 'Ultra wide with barrel distortion, color fringes and dark corners.',
    'wide_21': 'Wide angle lens with subtle vignette, perfect for landscapes.',
    'wide_street': 'Street wide shot with grain and vignette, urban feel.',
    'wide_arch': 'Architectural wide lens with minimal vignette, clean lines.',
    'fish_diag': 'Full-frame fisheye that fills the frame (Cycles only).',
    'fish_circle': 'Circular fisheye: a round picture in a black frame (Cycles only).',
    'fish_action': 'Action camera fisheye on a tiny sensor (Cycles only).',
    'macro_100': 'Sharp macro lens with subtle vignette, perfect for details.',
    'macro_60': 'Close-up macro with light fringes and vignette.',
    'macro_tilt': 'Very shallow focus that makes scenes look like miniatures.',
    'toy_plastic': 'Plastic toy look with distortion and grain, playful style.',
    'toy_pinhole': 'Pinhole effect with softness and high grain, vintage feel.',
    'toy_phone': 'Phone camera look with subtle distortion, casual style.',
    'toy_cctv': 'Security camera: strong barrel, cold color, soft and noisy.',
}
for _look_ in LOOKS:
    _look_['desc'] = DESCRIPTIONS.get(_look_['id'], '')

BY_ID = {look['id']: look for look in LOOKS}
assert len(BY_ID) == len(LOOKS)
