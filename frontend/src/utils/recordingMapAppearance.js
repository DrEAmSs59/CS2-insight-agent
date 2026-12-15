export function weatherEnvironment(weather) {
  if (weather === "blizzard") return "snow";
  if (weather === "sleet" || weather === "downpour") return "rain";
  if (weather === "thunderstorm" || weather === "thundersnow") return "night_storm";
  return weather;
}
