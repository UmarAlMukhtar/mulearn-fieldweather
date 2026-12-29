# Fieldweather

Fieldweather is a responsive city weather dashboard for the μLearn Weather App Challenge (`#cl-web-weather`). Search by city, choose a location from the matches, and view current conditions and a forecast in Celsius or Fahrenheit. The app was built with Codex assistance.

[Hosted app](https://mulearn-fieldweather.onrender.com/) · [GitHub repository](https://github.com/UmarAlMukhtar/mulearn-fieldweather)

The free Render service may take a moment to start after inactivity.

## Run locally

Use Python 3. The server uses the standard library, and the dashboard runs in a browser with plain HTML, CSS, and JavaScript.

```sh
python3 server.py
```

Open [Fieldweather on localhost](http://127.0.0.1:8766/). Choose **Explore example** to preview the layout with clearly labeled synthetic weather.

For live city search and weather, set `OPENWEATHER_API_KEY` in the server's environment and restart it. The command below shows the expected variable with a placeholder. Keep the real value in your shell or hosting provider's secret environment settings.

```sh
export OPENWEATHER_API_KEY='your-openweather-api-key'
python3 server.py
```

Copy the variable names from `.env.example` if needed. Set them in the environment before launching the server. GitHub and the browser do not need the key.

## How it works

The browser sends requests to the Python server on the same origin. The server adds the API key when it calls OpenWeather. The browser stores recent cities locally on the device.

| Route | Purpose |
| --- | --- |
| `GET /api/config` | Reports whether a provider key is configured |
| `GET /api/search?q=...` | Finds up to five matching locations through OpenWeather geocoding |
| `GET /api/weather?lat=...&lon=...&units=metric` | Gets current weather and the five-day, three-hour forecast for a location |
| `GET /healthz` | Reports whether the app server is running |

Weather times use the selected city's UTC offset from OpenWeather. The interface identifies the current data source and clearly labels the example preview. See the provider references for [geocoding](https://openweathermap.org/api/geocoding-api), [current weather](https://openweathermap.org/current), and [five-day forecast](https://openweathermap.org/forecast5).

## Deployment and verification

For a free Render web service, use `python3 server.py` as the start command and set `BIND=0.0.0.0` alongside the server-side API key. The server uses the host's `PORT` when set. The local defaults are `BIND=127.0.0.1` and `PORT=8766`.

Run the standard-library test suite locally:

```sh
python3 -m unittest discover -s tests -v
```

Seven Python tests passed with mocked upstream responses. Python compilation and JavaScript syntax checks passed. A Node check verified the synthetic example's unit conversions and city-local time formatting.

In Brave, the example preview fit 320, 768, 1024, and 1440 px widths without horizontal overflow. The logo loaded, Tab navigation reached the unit controls, and switching units changed 30 °C to 86 °F and 12 km/h to 8 mph. The run recorded no console messages.

On December 29, 2026, the new OpenWeather key initially returned HTTP 401 while activation was pending. Later that day, the hosted app returned five matches for Kochi, live current conditions for Kochi, Kerala, and 40 three-hour forecast intervals in both metric and imperial units. The live browser check also verified the unit toggle and the forecast layout at desktop and 320 px widths.

The challenge requests a hosted app link and a public GitHub repository link in Discord's `#task-dropbox` with `#cl-web-weather`. The challenge offers 100 Karma.
