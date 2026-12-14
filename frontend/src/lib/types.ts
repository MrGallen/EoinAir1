export interface Holiday {
  id: string;
  name: string;
  academic_year: string;
  start: string;
  end: string;
  reopen?: string;
  default_outbound_days: string[];
  default_return_days: string[];
  min_days: number;
  max_days?: number;
  note?: string;
}

export interface RegionOption {
  id: string;
  label: string;
}

export interface OriginOption {
  code: string;
  label: string;
}

export interface DestinationOption {
  code: string;
  label: string;
}

export interface DestinationModeOption {
  id: DestinationMode;
  label: string;
}

export interface AppConfig {
  origins: OriginOption[];
  default_origins: string[];
  regions: RegionOption[];
  default_regions: string[];
  destination_modes: DestinationModeOption[];
  destination_options: {
    countries: DestinationOption[];
    cities: DestinationOption[];
    airports: DestinationOption[];
  };
  providers: {
    auto: boolean;
    google_flights: boolean;
    fast_flights: boolean;
    swoop: boolean;
    ryanair: boolean;
    easyjet: boolean;
    aerlingus: boolean;
    serpapi: boolean;
    duffel: boolean;
  };
}

export type Provider =
  | "auto"
  | "google_flights"
  | "fast_flights"
  | "swoop"
  | "ryanair"
  | "easyjet"
  | "aerlingus"
  | "serpapi"
  | "duffel";
export type DateMode = "flexible" | "exact" | "range";
export type DestinationMode =
  | "regions"
  | "countries"
  | "cities"
  | "airports"
  | "anywhere";
export type SearchDepth = "fast" | "thorough" | "max";

export interface DateWindow {
  outbound_start: string;
  outbound_end: string;
  return_start: string;
  return_end: string;
}

export interface SearchRequest {
  origins: string[];
  destination_regions: string[];
  destination_mode: DestinationMode;
  destinations: string[];
  holiday: string | null;
  custom_start: string | null;
  custom_end: string | null;
  range_outbound_start: string | null;
  range_outbound_end: string | null;
  range_return_start: string | null;
  range_return_end: string | null;
  date_windows: DateWindow[];
  outbound_days: string[];
  return_days: string[];
  min_days: number;
  max_days: number | null;
  max_budget: number | null;
  min_price: number | null;
  airlines: string[];
  max_stops: number | null;
  direct: boolean;
  indirect: boolean;
  sort_by: "cheapest" | "duration" | "earliest" | "latest";
  date_mode: DateMode;
  search_depth: SearchDepth;
  outbound_time_from: string | null;
  outbound_time_to: string | null;
  return_time_from: string | null;
  return_time_to: string | null;
  provider: Provider;
}

export interface FlightResult {
  origin: string;
  destination: string;
  destination_city: string;
  destination_country: string;
  region: string | null;
  departure_date: string;
  return_date: string | null;
  departure_time: string | null;
  return_time: string | null;
  price: number;
  currency: string | null;
  duration_minutes: number | null;
  stops: number | null;
  airlines: string[];
  airline_names: string[];
  booking_url: string | null;
  calendar_days: number | null;
  nights: number | null;
  source: string | null;
}

export interface ProviderStat {
  provider: string;
  results: number;
  seconds: number;
  message: string | null;
}

export interface SearchResponse {
  results: FlightResult[];
  total: number;
  recommendations: FlightResult[];
  recommendations_total: number | null;
  recommendations_currency: string | null;
  cached: boolean;
  message: string | null;
  source: string | null;
  notice: string | null;
  providers_tried: string[];
  provider_stats: ProviderStat[];
}
