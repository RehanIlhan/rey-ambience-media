"""Labels for the long-video soundscapes (shared by daily.py and scripts/thumb.py)."""

# key: (title word, emoji, thumbnail tag, description noun, hashtags, is_rain)
SOUNDS = {
    "rain_calm": ("Calm rain", "🌧️", "RAIN SOUNDS", "rain", "#rain #rainsounds #rainforsleep", True),
    "rain_soft": ("Soft rain", "🌧️", "RAIN SOUNDS", "rain", "#rain #rainsounds #softrain", True),
    "rain_city": ("Rain", "🌧️", "RAIN SOUNDS", "rain", "#rain #rainsounds #cityrain", True),
    "rain_heavy": ("Heavy rain", "⛈️", "HEAVY RAIN", "heavy rain", "#heavyrain #rainsounds #rain", True),
    "storm": ("Thunderstorm", "⛈️", "THUNDERSTORM", "thunderstorm", "#thunderstorm #thunder #stormsounds", True),
    "stream": ("Flowing river", "🏞️", "FLOWING WATER", "flowing water", "#watersounds #riversounds #flowingwater", False),
    "water": ("Lapping water", "🌊", "WATER SOUNDS", "lapping water", "#watersounds #canal #calmwater", False),
    "fire": ("Crackling fire", "🔥", "FIREPLACE", "crackling fire", "#fireplace #firesounds #cracklingfire", False),
    "birds": ("Birdsong", "🐦", "BIRDSONG", "birdsong", "#birdsong #birdsounds #naturesounds", False),
    "waves": ("Sea waves", "🌊", "OCEAN WAVES", "sea waves", "#oceanwaves #wavesounds #seasounds", False),
    "wind": ("Winter wind", "🌬️", "WIND SOUNDS", "wind", "#windsounds #wind #winterambience", False),
}


def label(key):
    return SOUNDS.get(key, SOUNDS["rain_calm"])
