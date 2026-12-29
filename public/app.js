'use strict';

const byId = (id) => document.getElementById(id);
const state = { city: null, units: 'metric', example: false, request: null };
const cityStore = 'fieldweather-recent-v1';
const shortDate = { weekday: 'short', month: 'short', day: 'numeric' };
const clock = { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' };

function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

function cityName(city) {
  return [...new Set([city.name, city.state, city.country].filter(Boolean))].join(', ');
}

function isCity(city) {
  return city && typeof city.name === 'string' && city.name.length > 0 &&
    typeof city.country === 'string' && (!city.state || typeof city.state === 'string') &&
    Number.isFinite(city.lat) && Math.abs(city.lat) <= 90 &&
    Number.isFinite(city.lon) && Math.abs(city.lon) <= 180;
}

function cityTime(seconds, offset, options) {
  if (!Number.isFinite(seconds) || !Number.isFinite(offset)) return '—';
  const date = new Date((seconds + offset) * 1000);
  if (!Number.isFinite(date.getTime())) return '—';
  return new Intl.DateTimeFormat('en-GB', { ...options, timeZone: 'UTC' }).format(date);
}

function dateKey(seconds, offset) {
  return new Date((seconds + offset) * 1000).toISOString().slice(0, 10);
}

function timeElement(seconds, offset, options) {
  const time = element('time', cityTime(seconds, offset, options));
  const date = new Date(seconds * 1000);
  if (Number.isFinite(seconds) && Number.isFinite(date.getTime())) {
    time.dateTime = date.toISOString();
  }
  return time;
}

function numberLabel(value, suffix = '') {
  return Number.isFinite(value) ? `${Math.round(value)}${suffix}` : '—';
}

function degrees(value, example, mark = '') {
  const converted = example && state.units === 'imperial' && Number.isFinite(value)
    ? (value * 9) / 5 + 32 : value;
  return numberLabel(converted, `°${mark}`);
}

function weatherIcon(weather) {
  const icon = weather?.icon?.slice?.(0, 2);
  if (icon === '01' && weather.icon.endsWith('n')) return '☾';
  return { '01': '☀', '02': '⛅︎', '03': '☁', '04': '☁', '09': '☂',
    '10': '☂', '11': 'ϟ', '13': '❄', '50': '≋' }[icon] ?? '—';
}

function condition(weather) {
  const value = weather?.description;
  return typeof value === 'string' && value.length ? value[0].toUpperCase() + value.slice(1) : 'Unavailable';
}

function renderCurrent(current, offset, example) {
  const weather = current.weather?.[0];
  const unit = state.units === 'metric' ? 'C' : 'F';
  byId('weather-icon').textContent = weatherIcon(weather);
  byId('temperature').textContent = degrees(current.main?.temp, example, unit);
  byId('description').textContent = condition(weather);
  byId('feels').textContent = `Feels like ${degrees(current.main?.feels_like, example, unit)}`;
  const time = timeElement(current.dt, offset, { ...shortDate, ...clock });
  time.id = 'observed';
  byId('observed').replaceWith(time);

  const windSpeed = current.wind?.speed;
  const wind = !Number.isFinite(windSpeed) ? '—' : state.units === 'metric'
    ? numberLabel(windSpeed * 3.6, ' km/h') : numberLabel(example ? windSpeed * 2.23694 : windSpeed, ' mph');
  const stats = [
    ['Observed low', degrees(current.main?.temp_min, example, unit)],
    ['Observed high', degrees(current.main?.temp_max, example, unit)],
    ['Cloud cover', numberLabel(current.clouds?.all, '%')],
    ['Humidity', numberLabel(current.main?.humidity, '%')],
    ['Pressure', numberLabel(current.main?.pressure, ' hPa')],
    ['Wind', wind],
    ['Sunrise', cityTime(current.sys?.sunrise, offset, clock)],
    ['Sunset', cityTime(current.sys?.sunset, offset, clock)],
  ];
  byId('metrics').replaceChildren(...stats.map(([label, value]) => {
    const row = element('div');
    row.append(element('dt', label), element('dd', value));
    return row;
  }));
}

function renderForecast(entries, offset, example) {
  const usable = entries.filter((entry) => Number.isFinite(entry?.dt) &&
    Math.abs(entry.dt) < 8.64e12 && Number.isFinite(entry.main?.temp));
  byId('hourly').replaceChildren(...usable.slice(0, 8).map((entry) => {
    const weather = entry.weather?.[0];
    const icon = element('span', weatherIcon(weather), 'forecast-icon');
    icon.setAttribute('aria-hidden', 'true');
    const row = element('li');
    row.append(timeElement(entry.dt, offset, { weekday: 'short', ...clock }), icon,
      element('strong', degrees(entry.main.temp, example)), element('small', condition(weather)));
    return row;
  }));
  const days = Map.groupBy(usable, (entry) => dateKey(entry.dt, offset));
  const rows = [...days.values()].map((day) => {
    const row = element('li');
    const temperatures = day.map((entry) => entry.main.temp);
    const midday = day.reduce((best, entry) => {
      const distance = (item) => Math.abs(new Date((item.dt + offset) * 1000).getUTCHours() - 12);
      return distance(entry) < distance(best) ? entry : best;
    });
    const date = timeElement(day[0].dt, offset, shortDate);
    date.className = 'daily-date';
    row.append(date, element('small', `Near noon: ${condition(midday.weather?.[0])}`),
      element('span', `${degrees(Math.min(...temperatures), example)} to ${degrees(Math.max(...temperatures), example)}`, 'daily-range'));
    return row;
  });
  if (!rows.length) {
    byId('hourly').append(element('li', 'No intervals available.'));
    rows.push(element('li', 'No daily outlook available.'));
  }
  byId('daily').replaceChildren(...rows);
}

function renderWeather(weather, city, example, focus) {
  if (!weather.current?.main || !Array.isArray(weather.forecast?.list)) {
    throw new Error('The weather service returned an incomplete forecast.');
  }
  const offset = Number.isFinite(weather.forecast.city?.timezone)
    ? weather.forecast.city.timezone : Number.isFinite(weather.current.timezone) ? weather.current.timezone : 0;
  byId('location').textContent = cityName(city);
  renderCurrent(weather.current, offset, example);
  renderForecast(weather.forecast.list, offset, example);
  const fetched = Date.parse(weather.fetchedAt) / 1000;
  byId('updated').textContent = example ? 'Illustrative forecast. Dates and readings are fixed.' :
    `Retrieved ${cityTime(fetched, offset, { ...shortDate, ...clock })} city time${weather.cached ? ' · cached response' : ''}`;
  byId('example-notice').hidden = !example;
  byId('conditions').hidden = false;
  if (focus) byId('location').focus();
}

function recentCities() {
  try {
    const saved = JSON.parse(localStorage.getItem(cityStore) || '[]');
    return Array.isArray(saved) ? saved.filter(isCity).slice(0, 5) : [];
  } catch {
    return [];
  }
}

function remember(city) {
  const previous = recentCities().filter((item) => item.lat !== city.lat || item.lon !== city.lon);
  try { localStorage.setItem(cityStore, JSON.stringify([city, ...previous].slice(0, 5))); } catch { /* Storage disabled. */ }
  renderRecent();
}

function cityButton(city) {
  const button = element('button', cityName(city));
  button.type = 'button';
  button.addEventListener('click', () => loadWeather(city, false, true));
  const row = element('li');
  row.append(button);
  return row;
}

function renderRecent() {
  const recents = recentCities();
  byId('recents').hidden = byId('query').disabled || !recents.length;
  byId('recent-list').replaceChildren(...recents.map(cityButton));
}

async function requestJSON(path, signal) {
  const response = await fetch(path, { signal });
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(problem.error?.message || 'The weather service is temporarily unavailable.');
  }
  return response.json();
}

function startRequest(message) {
  state.request?.abort();
  state.request = new AbortController();
  byId('status').textContent = message;
  byId('retry').hidden = true;
  return state.request;
}

function showError(error, request) {
  if (request.signal.aborted) return;
  byId('status').textContent = error instanceof TypeError
    ? 'Unable to connect to the weather service. Check your network and try again.'
    : error.message;
}

async function loadWeather(city, example, focus) {
  const request = startRequest(example ? 'Loading example…' : `Loading weather for ${cityName(city)}…`);
  state.city = city;
  state.example = example;
  byId('conditions').hidden = true;
  byId('example-notice').hidden = true;
  byId('results').hidden = true;
  try {
    const parameters = new URLSearchParams({ lat: city.lat, lon: city.lon, units: state.units });
    const data = await requestJSON(example ? '/example.json' : `/api/weather?${parameters}`, request.signal);
    if (request.signal.aborted) return;
    renderWeather(data, city, example, focus);
    byId('status').textContent = focus ? '' : `Weather updated in ${state.units === 'metric' ? 'Celsius' : 'Fahrenheit'}.`;
    if (!example) remember(city);
  } catch (error) {
    showError(error, request);
    if (!request.signal.aborted) byId('retry').hidden = false;
  }
}

byId('search').addEventListener('submit', async (event) => {
  event.preventDefault();
  const query = byId('query').value.trim();
  if (!query) {
    byId('status').textContent = 'Enter a city name.';
    return;
  }
  const request = startRequest(`Searching for ${query}…`);
  state.city = null;
  byId('results').hidden = true;
  byId('conditions').hidden = true;
  byId('example-notice').hidden = true;
  try {
    const result = await requestJSON(`/api/search?${new URLSearchParams({ q: query })}`, request.signal);
    if (request.signal.aborted) return;
    const cities = Array.isArray(result.cities) ? result.cities.filter(isCity) : [];
    byId('results').replaceChildren(...cities.map(cityButton));
    byId('results').hidden = !cities.length;
    byId('status').textContent = cities.length
      ? `${cities.length} matching ${cities.length === 1 ? 'city' : 'cities'}. Choose a location.`
      : 'No cities found. Try a different spelling or add a country code.';
    if (cities.length && [byId('query'), byId('search-button')].includes(document.activeElement)) {
      byId('results').querySelector('button').focus();
    }
  } catch (error) {
    showError(error, request);
  }
});

document.querySelectorAll('input[name="units"]').forEach((input) => {
  input.addEventListener('change', () => {
    state.units = input.value;
    if (state.city) loadWeather(state.city, state.example, false);
  });
});

byId('example').addEventListener('click', () => loadWeather({
  name: 'Kochi', state: 'Kerala', country: 'IN', lat: 9.93, lon: 76.27,
}, true, true));

async function configure() {
  const request = startRequest('Checking live weather availability…');
  try {
    const { configured } = await requestJSON('/api/config', request.signal);
    if (request.signal.aborted) return;
    byId('query').disabled = !configured;
    byId('search-button').disabled = !configured;
    byId('example').hidden = Boolean(configured);
    byId('status').textContent = configured ? '' : 'Live weather is unavailable until an OpenWeather key is configured.';
    renderRecent();
  } catch (error) {
    showError(error, request);
    if (!request.signal.aborted) {
      byId('retry').hidden = false;
      byId('example').hidden = false;
    }
  }
}

byId('retry').addEventListener('click', () => {
  if (state.city) loadWeather(state.city, state.example, true);
  else configure();
});

configure();
