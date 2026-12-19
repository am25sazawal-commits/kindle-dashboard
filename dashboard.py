import datetime
import json
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw, ImageFont

# Kindle dashboard settings
WIDTH, HEIGHT = 1072, 1448
LAT, LON = 28.61, 77.21
TIMEZONE = "Asia/Kolkata"

QUOTES = [
    "Small steps still count.",
    "Keep going, you are closer than you think.",
    "Do the next thing.",
    "Progress, not perfection.",
    "One good day at a time.",
    "Start where you are.",
    "Patience, then payoff.",
]

# CPCB National Air Quality Index concentration breakpoints.
# (concentration low, concentration high, AQI low, AQI high)
# PM2.5, PM10, NO2, SO2, NH3 and O3 concentrations are in ug/m3.
# CO concentrations are converted from ug/m3 to mg/m3 before calculation.
# Continuous boundaries are used for interpolation to avoid decimal gaps.
CPCB_BREAKPOINTS = {
    "pm2_5": [
        (0, 30, 0, 50),
        (30, 60, 51, 100),
        (60, 90, 101, 200),
        (90, 120, 201, 300),
        (120, 250, 301, 400),
        (250, 500, 401, 500),
    ],
    "pm10": [
        (0, 50, 0, 50),
        (50, 100, 51, 100),
        (100, 250, 101, 200),
        (250, 350, 201, 300),
        (350, 430, 301, 400),
        (430, 600, 401, 500),
    ],
    "nitrogen_dioxide": [
        (0, 40, 0, 50),
        (40, 80, 51, 100),
        (80, 180, 101, 200),
        (180, 280, 201, 300),
        (280, 400, 301, 400),
        (400, 1000, 401, 500),
    ],
    "sulphur_dioxide": [
        (0, 40, 0, 50),
        (40, 80, 51, 100),
        (80, 380, 101, 200),
        (380, 800, 201, 300),
        (800, 1600, 301, 400),
        (1600, 2000, 401, 500),
    ],
    "ozone": [
        (0, 50, 0, 50),
        (50, 100, 51, 100),
        (100, 168, 101, 200),
        (168, 208, 201, 300),
        (208, 748, 301, 400),
        (748, 1000, 401, 500),
    ],
    "ammonia": [
        (0, 200, 0, 50),
        (200, 400, 51, 100),
        (400, 800, 101, 200),
        (800, 1200, 201, 300),
        (1200, 1800, 301, 400),
        (1800, 2400, 401, 500),
    ],
    "carbon_monoxide": [
        (0, 1.0, 0, 50),
        (1.0, 2.0, 51, 100),
        (2.0, 10.0, 101, 200),
        (10.0, 17.0, 201, 300),
        (17.0, 34.0, 301, 400),
        (34.0, 50.0, 401, 500),
    ],
}


def get_font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default()


def fetch_json(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "KindleDashboard/1.0"}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def weather_description(code):
    descriptions = {
        0: "Clear sky",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Fog",
        48: "Freezing fog",
        51: "Light drizzle",
        53: "Drizzle",
        55: "Heavy drizzle",
        61: "Light rain",
        63: "Rain",
        65: "Heavy rain",
        71: "Light snow",
        73: "Snow",
        75: "Heavy snow",
        80: "Rain showers",
        81: "Rain showers",
        82: "Heavy showers",
        95: "Thunderstorm",
        96: "Thunderstorm with hail",
        99: "Severe thunderstorm",
    }
    return descriptions.get(code, "Conditions unavailable")


def get_weather():
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={LAT}&longitude={LON}"
        "&current=temperature_2m,weather_code"
        "&daily=temperature_2m_max,temperature_2m_min,"
        "sunrise,sunset,weather_code"
        "&forecast_days=3"
        "&timezone=Asia%2FKolkata"
    )

    try:
        data = fetch_json(url)
        current = data["current"]
        daily = data["daily"]

        forecast = []
        for i in range(min(3, len(daily["time"]))):
            day = datetime.date.fromisoformat(daily["time"][i])
            forecast.append(
                f"{day.strftime('%a')} "
                f"{round(daily['temperature_2m_min'][i])}-"
                f"{round(daily['temperature_2m_max'][i])}C"
            )

        return {
            "temperature": round(current["temperature_2m"]),
            "condition": weather_description(current["weather_code"]),
            "forecast": forecast,
            "sunrise": daily["sunrise"][0][-5:],
            "sunset": daily["sunset"][0][-5:],
        }
    except Exception as error:
        print("Weather error:", error)
        return None


def calculate_sub_index(value, pollutant):
    for low, high, aqi_low, aqi_high in CPCB_BREAKPOINTS[pollutant]:
        if low <= value <= high:
            if high == low:
                return None
            result = (
                (aqi_high - aqi_low) * (value - low) / (high - low)
                + aqi_low
            )
            return round(result)

    # Values above the highest published breakpoint are capped at 500.
    if value > CPCB_BREAKPOINTS[pollutant][-1][1]:
        return 500
    return None


def indian_aqi_category(aqi):
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Satisfactory"
    if aqi <= 200:
        return "Moderately Polluted"
    if aqi <= 300:
        return "Poor"
    if aqi <= 400:
        return "Very Poor"
    return "Severe"


def get_aqi():
    """
    Estimate CPCB-style AQI from Open-Meteo modelled pollutant data.

    CPCB uses 24-hour averages for most pollutants and 8-hour averages
    for CO and ozone. This function takes the latest completed hourly
    samples available from the API. It is an estimate, not an official
    CPCB monitoring-station reading.
    """
    pollutants = [
        "pm2_5",
        "pm10",
        "nitrogen_dioxide",
        "sulphur_dioxide",
        "ozone",
        "ammonia",
        "carbon_monoxide",
    ]

    url = (
        "https://air-quality-api.open-meteo.com/v1/air-quality"
        f"?latitude={LAT}&longitude={LON}"
        "&hourly=" + ",".join(pollutants)
        + "&past_days=2&forecast_days=1"
        "&timezone=Asia%2FKolkata"
    )

    try:
        data = fetch_json(url)
        hourly = data["hourly"]
        timestamps = hourly["time"]

        now_local = datetime.datetime.now(
            datetime.timezone(datetime.timedelta(hours=5, minutes=30))
        ).replace(tzinfo=None)

        # Find the latest hourly record that is not in the future.
        valid_indices = []
        for index, timestamp in enumerate(timestamps):
            sample_time = datetime.datetime.fromisoformat(timestamp)
            if sample_time <= now_local:
                valid_indices.append(index)

        if not valid_indices:
            return "Indian AQI unavailable"

        end_index = valid_indices[-1] + 1
        sub_indices = {}
        concentrations = {}

        for pollutant in pollutants:
            values = hourly.get(pollutant, [])
            window = 8 if pollutant in ("carbon_monoxide", "ozone") else 24

            start_index = max(0, end_index - window)
            recent = [
                value for value in values[start_index:end_index]
                if value is not None
            ]

            # Require a complete window rather than presenting a misleading
            # partial-day average.
            if len(recent) < window:
                continue

            average = sum(recent) / len(recent)

            # Open-Meteo provides CO in ug/m3; CPCB CO breakpoints use mg/m3.
            if pollutant == "carbon_monoxide":
                average /= 1000

            concentrations[pollutant] = average
            sub_index = calculate_sub_index(average, pollutant)

            if sub_index is not None:
                sub_indices[pollutant] = sub_index

        if not sub_indices:
            return "Indian AQI: insufficient pollutant data"

        overall_aqi = max(sub_indices.values())
        category = indian_aqi_category(overall_aqi)

        if "pm2_5" in concentrations:
            pm25_text = f"PM2.5 {concentrations['pm2_5']:.1f} ug/m3"
        else:
            pm25_text = "PM2.5 unavailable"

        return f"Indian AQI: {overall_aqi} ({category}) | {pm25_text}"

    except Exception as error:
        print("AQI error:", error)
        return "Indian AQI unavailable"


def get_news():
    try:
        query = urllib.parse.quote("India latest news")
        url = (
            "https://news.google.com/rss/search"
            f"?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
        )

        request = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"}
        )

        with urllib.request.urlopen(request, timeout=20) as response:
            root = ET.fromstring(response.read())

        headlines = []
        for item in root.findall(".//item"):
            title = item.findtext("title")
            if title:
                headlines.append(title.strip())
            if len(headlines) >= 3:
                break

        return headlines or ["No headlines available"]

    except Exception as error:
        print("News error:", error)
        return ["News unavailable"]


def get_todos():
    try:
        with open("todo.txt", encoding="utf-8") as file:
            return [line.strip() for line in file if line.strip()]
    except FileNotFoundError:
        return []


def draw_wrapped(draw, text, x, y, font, max_width, fill=0, line_spacing=7):
    words = text.split()
    lines = []
    current = ""

    for word in words:
        candidate = current + (" " if current else "") + word
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word

    if current:
        lines.append(current)

    line_height = getattr(font, "size", 20) + line_spacing
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height

    return y


def separator(draw, y):
    draw.line((60, y, WIDTH - 60, y), fill=0, width=3)


def main():
    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    now = datetime.datetime.now(ist)

    print("Fetching weather, AQI and news...")
    weather = get_weather()
    aqi = get_aqi()
    news = get_news()
    todos = get_todos()

    image = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)

    # Clock and date
    draw.text(
        (60, 35), now.strftime("%I:%M %p"),
        font=get_font(150, True), fill=0
    )
    draw.text(
        (60, 210), now.strftime("%A, %d %B %Y"),
        font=get_font(46), fill=0
    )
    separator(draw, 285)

    # Weather and forecast
    draw.text(
        (60, 310), "DELHI WEATHER",
        font=get_font(42, True), fill=0
    )

    if weather:
        draw.text(
            (60, 365),
            f"{weather['temperature']} C | {weather['condition']}",
            font=get_font(36), fill=0
        )
        draw.text(
            (60, 420), "3-DAY FORECAST",
            font=get_font(27, True), fill=0
        )

        forecast_y = 462
        for item in weather["forecast"]:
            draw.text(
                (60, forecast_y), item,
                font=get_font(26), fill=0
            )
            forecast_y += 34

        sun_text = (
            f"Sunrise: {weather['sunrise']}    "
            f"Sunset: {weather['sunset']}"
        )
    else:
        draw.text(
            (60, 365), "Weather unavailable",
            font=get_font(36), fill=0
        )
        sun_text = "Sunrise / Sunset unavailable"

    # AQI
    draw.text(
        (60, 570), "AIR QUALITY",
        font=get_font(32, True), fill=0
    )
    draw_wrapped(
        draw, aqi, 60, 612,
        get_font(25), WIDTH - 120
    )

    # Sunrise and sunset
    draw.text(
        (60, 665), sun_text,
        font=get_font(28), fill=0
    )
    separator(draw, 720)

    # To-do list
    draw.text(
        (60, 745), "TODAY'S TO-DO",
        font=get_font(42, True), fill=0
    )

    y = 805
    for task in todos[:3]:
        y = draw_wrapped(
            draw, "[ ] " + task,
            60, y, get_font(29), WIDTH - 120
        )
        y += 8

    if not todos:
        draw.text(
            (60, y), "No tasks added yet.",
            font=get_font(29), fill=0
        )

    separator(draw, 965)

    # News headlines
    draw.text(
        (60, 990), "LATEST NEWS",
        font=get_font(40, True), fill=0
    )

    y = 1045
    for number, headline in enumerate(news, 1):
        y = draw_wrapped(
            draw, f"{number}. {headline}",
            60, y, get_font(24), WIDTH - 120,
            line_spacing=4
        )
        y += 8

    # Daily quote
    separator(draw, 1320)
    quote = QUOTES[now.timetuple().tm_yday % len(QUOTES)]
    draw_wrapped(
        draw, quote, 60, 1350,
        get_font(29, True), WIDTH - 120
    )

    image.save("dashboard.png")
    print("Dashboard saved as dashboard.png")


if __name__ == "__main__":
    main()
