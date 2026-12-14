'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { addDays, differenceInCalendarDays, format, parseISO } from 'date-fns';
import { fetchConfig, fetchHolidays, searchFlights } from '@/lib/api';
import {
  formatCurrency,
  formatDate,
  formatDateLong,
  formatDuration,
  formatStops,
  formatTripLength,
  todayIso,
} from '@/lib/format';
import type {
  AppConfig,
  DateMode,
  DestinationMode,
  FlightResult,
  Holiday,
  Provider,
  ProviderStat,
  SearchDepth,
  SearchRequest,
} from '@/lib/types';

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const ALL_EXCEPT_UK_IE = 'all_except_uk_ie';

const FALLBACK_DESTINATION_MODES: { id: DestinationMode; label: string }[] = [
  { id: 'regions', label: 'Regions' },
  { id: 'countries', label: 'Countries' },
  { id: 'cities', label: 'Cities' },
  { id: 'airports', label: 'Airports' },
  { id: 'anywhere', label: 'Anywhere' },
];

const FALLBACK_REGIONS = [
  { id: 'all_except_uk_ie', label: 'Everywhere (except UK & Ireland)' },
  { id: 'united_kingdom', label: 'United Kingdom' },
  { id: 'europe', label: 'Europe' },
  { id: 'north_america', label: 'North America' },
  { id: 'latin_america', label: 'Latin America' },
  { id: 'caribbean', label: 'Caribbean' },
  { id: 'africa', label: 'Africa' },
  { id: 'middle_east', label: 'Middle East' },
  { id: 'asia_pacific', label: 'Asia & Oceania' },
];

function addDaysIso(value: string, days: number): string {
  return format(addDays(parseISO(value), days), 'yyyy-MM-dd');
}

function weekdayOf(value: string): string {
  return DAYS[(parseISO(value).getDay() + 6) % 7];
}

function minutesOfDay(value: string | null): number | null {
  if (!value) return null;
  const [hours, minutes] = value.slice(0, 5).split(':').map(Number);
  if (Number.isNaN(hours) || Number.isNaN(minutes)) return null;
  return hours * 60 + minutes;
}

function timeInWindow(
  value: string | null,
  from: string,
  to: string,
): boolean {
  if (!from && !to) return true;
  const current = minutesOfDay(value);
  if (current === null) return false;
  if (from && current < (minutesOfDay(from) ?? 0)) return false;
  if (to && current > (minutesOfDay(to) ?? 24 * 60)) return false;
  return true;
}

function tripLength(result: FlightResult): number | null {
  if (result.calendar_days !== null) return result.calendar_days;
  if (!result.return_date) return null;
  return differenceInCalendarDays(
    parseISO(result.return_date),
    parseISO(result.departure_date),
  ) + 1;
}

function defaultRangeDates(start: string, end: string) {
  const startDate = parseISO(start);
  const endDate = parseISO(end);
  const saturdayOffset = (6 - startDate.getDay() + 7) % 7;
  const saturday = addDaysIso(start, saturdayOffset);
  const windowDays =
    Math.round((endDate.getTime() - startDate.getTime()) / 86400000) + 1;

  let outStart: string;
  let outEnd: string;
  let retStart: string;
  let retEnd: string;

  if (windowDays <= 4) {
    outStart = addDaysIso(saturday, -1);
    outEnd = saturday;
    retStart = addDaysIso(saturday, 2);
    retEnd = retStart;
  } else {
    outStart = saturday;
    outEnd = addDaysIso(saturday, 2);
    retStart = addDaysIso(saturday, 6);
    retEnd = addDaysIso(saturday, 8);
  }

  const clamp = (value: string) =>
    value < start ? start : value > end ? end : value;
  outStart = clamp(outStart);
  outEnd = clamp(outEnd);
  retStart = clamp(retStart);
  retEnd = clamp(retEnd);
  if (outEnd < outStart) outEnd = outStart;
  if (retStart < outEnd) retStart = outEnd;
  if (retEnd < retStart) retEnd = retStart;

  return { outStart, outEnd, retStart, retEnd };
}

function DateField({
  label,
  value,
  onChange,
  disabled = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return (
    <label className="text-xs font-medium text-slate-500">
      {label}
      <div className="mt-1 flex items-center gap-1">
        <button
          type="button"
          className="rounded-lg border border-slate-200 px-2 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-40"
          onClick={() => onChange(addDaysIso(value, -1))}
          disabled={!value || disabled}
        >
          −
        </button>
        <input
          type="date"
          className="min-w-0 flex-1 rounded-lg border border-slate-200 p-2 text-sm disabled:bg-slate-100 disabled:text-slate-400"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          disabled={disabled}
        />
        <button
          type="button"
          className="rounded-lg border border-slate-200 px-2 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-40"
          onClick={() => onChange(addDaysIso(value, 1))}
          disabled={!value || disabled}
        >
          +
        </button>
      </div>
      {value && (
        <p className="mt-1 text-xs text-slate-500">
          {format(parseISO(value), 'EEE d MMM')}
        </p>
      )}
    </label>
  );
}

function Chip({
  active,
  children,
  onClick,
  disabled = false,
}: {
  active: boolean;
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`rounded-full px-3 py-1 text-sm font-medium transition ${
        disabled
          ? 'cursor-not-allowed bg-slate-100 text-slate-400'
          : active
            ? 'bg-sky-600 text-white shadow-sm'
            : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
      }`}
    >
      {children}
    </button>
  );
}

function ResultCard({ result }: { result: FlightResult }) {
  return (
    <article className="rounded-xl border border-slate-100 bg-slate-50 p-4 transition hover:shadow-md">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-bold text-slate-900">
            {result.origin} → {result.destination}
          </p>
          <p className="truncate text-sm text-slate-500">
            {result.destination_city}, {result.destination_country}
          </p>
          <div className="mt-2 grid gap-1 text-sm text-slate-700">
            <p>
              <span className="font-medium">Out</span> {formatDate(result.departure_date)} · {result.departure_time ?? '—'}
            </p>
            <p>
              <span className="font-medium">Back</span> {formatDate(result.return_date)} · {result.return_time ?? '—'}
            </p>
          </div>
          <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-600">
            <span className="rounded-full bg-white px-2 py-1 ring-1 ring-slate-200">
              {formatStops(result.stops)}
            </span>
            <span className="rounded-full bg-white px-2 py-1 ring-1 ring-slate-200">
              {formatDuration(result.duration_minutes)}
            </span>
            <span className="rounded-full bg-white px-2 py-1 ring-1 ring-slate-200">
              {formatTripLength(result.calendar_days, result.nights)}
            </span>
            {result.source && (
              <span className="rounded-full bg-emerald-50 px-2 py-1 text-emerald-700 ring-1 ring-emerald-100">
                {result.source}
              </span>
            )}
          </div>
          {result.airline_names.length > 0 && (
            <p className="mt-2 text-xs text-slate-500">
              {result.airline_names.join(', ')}
            </p>
          )}
        </div>
        <div className="shrink-0 text-right">
          <p className="text-xl font-extrabold text-sky-600">
            {formatCurrency(result.price)}
          </p>
          <p className="text-xs text-slate-500">{result.currency ?? 'EUR'}</p>
          {result.booking_url && (
            <a
              href={result.booking_url}
              target="_blank"
              rel="noreferrer"
              className="mt-2 inline-block text-xs font-semibold text-emerald-600 hover:underline"
            >
              Book
            </a>
          )}
        </div>
      </div>
    </article>
  );
}

export default function Home() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [holidays, setHolidays] = useState<Holiday[]>([]);
  const [holidayError, setHolidayError] = useState('');
  const [holidaysLoading, setHolidaysLoading] = useState(true);
  const [holidayReload, setHolidayReload] = useState(0);
  const [holidayId, setHolidayId] = useState('');
  const [provider, setProvider] = useState<Provider>('auto');
  const [dateMode, setDateMode] = useState<DateMode>('range');
  const [searchDepth, setSearchDepth] = useState<SearchDepth>('thorough');

  const [origins, setOrigins] = useState<string[]>(['DUB', 'NOC', 'BFS', 'BHD', 'LDY']);
  const [regions, setRegions] = useState<string[]>(['all_except_uk_ie']);
  const [destinationMode, setDestinationMode] = useState<DestinationMode>('regions');
  const [destinationInput, setDestinationInput] = useState('');
  const [outboundDays, setOutboundDays] = useState(['Fri', 'Sat', 'Sun']);
  const [returnDays, setReturnDays] = useState(['Sat', 'Sun']);

  const [minDays, setMinDays] = useState(3);
  const [maxDays, setMaxDays] = useState(14);
  const [direct, setDirect] = useState(true);
  const [indirect, setIndirect] = useState(false);
  const [sortBy, setSortBy] = useState<'cheapest' | 'duration' | 'earliest' | 'latest'>('cheapest');
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [rangeOutboundStart, setRangeOutboundStart] = useState('');
  const [rangeOutboundEnd, setRangeOutboundEnd] = useState('');
  const [rangeReturnStart, setRangeReturnStart] = useState('');
  const [rangeReturnEnd, setRangeReturnEnd] = useState('');
  const [extraWindows, setExtraWindows] = useState<
    { outStart: string; outEnd: string; retStart: string; retEnd: string }[]
  >([]);

  const shiftDate = (value: string, days: number): string => {
    if (!value) return value;
    return format(addDays(parseISO(value), days), 'yyyy-MM-dd');
  };

  const setRangeDates = (next: {
    outStart: string;
    outEnd: string;
    retStart: string;
    retEnd: string;
  }) => {
    setRangeOutboundStart(next.outStart);
    setRangeOutboundEnd(next.outEnd);
    setRangeReturnStart(next.retStart);
    setRangeReturnEnd(next.retEnd);

    const starts = [next.outStart, next.retStart].filter(Boolean);
    const ends = [next.outEnd, next.retEnd].filter(Boolean);
    if (starts.length === 0 || ends.length === 0) return;

    const minStart = starts.reduce((a, b) => (a < b ? a : b));
    const maxEnd = ends.reduce((a, b) => (a > b ? a : b));
    const windowStart =
      customStart && customStart < minStart ? customStart : minStart;
    const windowEnd = customEnd && customEnd > maxEnd ? customEnd : maxEnd;

    if (windowStart !== customStart || windowEnd !== customEnd) {
      setHolidayId('');
      setCustomStart(windowStart);
      setCustomEnd(windowEnd);
    }
  };

  const clampRangeDatesToWindow = (start: string, end: string) => {
    if (dateMode !== 'range' || !start || !end) return;
    const clamp = (value: string) =>
      !value ? value : value < start ? start : value > end ? end : value;

    const outStart = clamp(rangeOutboundStart) || start;
    let outEnd = clamp(rangeOutboundEnd) || end;
    const retStart = clamp(rangeReturnStart) || start;
    let retEnd = clamp(rangeReturnEnd) || end;
    if (outEnd < outStart) outEnd = outStart;
    if (retEnd < retStart) retEnd = retStart;

    if (retEnd <= outStart) {
      const fallback = defaultRangeDates(start, end);
      setRangeDates(fallback);
      return;
    }

    setRangeDates({ outStart, outEnd, retStart, retEnd });
  };

  const addDateWindow = () => {
    const fallbackStart = customStart || todayIso();
    const fallbackEnd = customEnd || addDaysIso(fallbackStart, 14);
    setExtraWindows([
      ...extraWindows,
      defaultRangeDates(fallbackStart, fallbackEnd),
    ]);
  };

  const updateDateWindow = (
    index: number,
    next: { outStart: string; outEnd: string; retStart: string; retEnd: string },
  ) => {
    setExtraWindows(
      extraWindows.map((window, position) =>
        position === index ? next : window,
      ),
    );
  };

  const removeDateWindow = (index: number) => {
    setExtraWindows(extraWindows.filter((_, position) => position !== index));
  };

  const toggleDestination = (value: string) => {
    if (destinations.includes(value)) {
      setDestinationInput(
        destinations.filter((item) => item !== value).join(', '),
      );
      return;
    }
    setDestinationInput([...destinations, value].join(', '));
  };

  const [outboundTimeFrom, setOutboundTimeFrom] = useState('');
  const [outboundTimeTo, setOutboundTimeTo] = useState('');
  const [returnTimeFrom, setReturnTimeFrom] = useState('');
  const [returnTimeTo, setReturnTimeTo] = useState('');

  const [results, setResults] = useState<FlightResult[]>([]);
  const [recommendations, setRecommendations] = useState<FlightResult[]>([]);
  const [recommendationsTotal, setRecommendationsTotal] = useState<
    number | null
  >(null);
  const [recommendationsCurrency, setRecommendationsCurrency] = useState<
    string | null
  >(null);
  const [resultAirline, setResultAirline] = useState('all');
  const [resultStops, setResultStops] = useState<'any' | 'direct' | 'oneplus'>('any');
  const [resultMinPrice, setResultMinPrice] = useState('');
  const [resultMaxPrice, setResultMaxPrice] = useState('');
  const [resultOutboundTimeFrom, setResultOutboundTimeFrom] = useState('');
  const [resultOutboundTimeTo, setResultOutboundTimeTo] = useState('');
  const [resultReturnTimeFrom, setResultReturnTimeFrom] = useState('');
  const [resultReturnTimeTo, setResultReturnTimeTo] = useState('');
  const [resultOutboundDay, setResultOutboundDay] = useState('all');
  const [resultReturnDay, setResultReturnDay] = useState('all');
  const [resultMinLength, setResultMinLength] = useState('');
  const [resultMaxLength, setResultMaxLength] = useState('');
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('');
  const [notice, setNotice] = useState('');
  const [source, setSource] = useState<string | null>(null);
  const [providersTried, setProvidersTried] = useState<string[]>([]);
  const [providerStats, setProviderStats] = useState<ProviderStat[]>([]);
  const [cached, setCached] = useState(false);
  const searchController = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      const controller = searchController.current;
      searchController.current = null;
      controller?.abort();
    };
  }, []);

  const applyHoliday = useCallback((holiday: Holiday) => {
    setHolidayId(holiday.id);
    setCustomStart(holiday.start);
    setCustomEnd(holiday.end);
    setOutboundDays(holiday.default_outbound_days);
    setReturnDays(holiday.default_return_days);
    setMinDays(holiday.min_days);
    setMaxDays(holiday.max_days ?? 14);

    const range = defaultRangeDates(holiday.start, holiday.end);
    setRangeOutboundStart(range.outStart);
    setRangeOutboundEnd(range.outEnd);
    setRangeReturnStart(range.retStart);
    setRangeReturnEnd(range.retEnd);
    setExtraWindows([]);
  }, []);

  useEffect(() => {
    let cancelled = false;

    fetchConfig()
      .then((appConfig) => {
        if (cancelled) return;
        setConfig(appConfig);
        setOrigins(appConfig.default_origins);
        setRegions(appConfig.default_regions);
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setMessage(
            error instanceof Error
              ? error.message
              : 'Could not load the backend configuration.',
          );
        }
      });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;

    fetchHolidays()
      .then((holidayList) => {
        if (cancelled) return;
        setHolidays(holidayList);
        setHolidayError('');
        const next = holidayList.find((holiday) => holiday.end >= todayIso());
        if (next) applyHoliday(next);
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setHolidayError(
            error instanceof Error
              ? error.message
              : 'Could not load holidays from the backend.',
          );
        }
      })
      .finally(() => {
        if (!cancelled) setHolidaysLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [applyHoliday, holidayReload]);

  const selectedHoliday = useMemo(
    () => holidays.find((holiday) => holiday.id === holidayId),
    [holidayId, holidays],
  );

  const holidayGroups = useMemo(() => {
    const groups = new Map<string, Holiday[]>();
    for (const holiday of holidays) {
      if (holiday.end < todayIso()) continue;
      const key = String(Number(holiday.start.slice(0, 4)));
      const items = groups.get(key) ?? [];
      items.push(holiday);
      groups.set(key, items);
    }
    return Array.from(groups.entries()).sort(([a], [b]) => a.localeCompare(b));
  }, [holidays]);

  const isSummer = Boolean(
    selectedHoliday?.id?.includes('summer') ||
      selectedHoliday?.name?.toLowerCase().includes('summer'),
  );
  const isEaster = Boolean(
    selectedHoliday?.id?.includes('easter') ||
      selectedHoliday?.name?.toLowerCase().includes('easter'),
  );

  const originOptions = config?.origins ?? [
    { code: 'DUB', label: 'Dublin' },
    { code: 'NOC', label: 'Knock' },
    { code: 'BFS', label: 'Belfast International' },
    { code: 'BHD', label: 'Belfast City' },
    { code: 'LDY', label: 'Derry' },
    { code: 'SNN', label: 'Shannon' },
  ];

  const regionOptions = config?.regions ?? FALLBACK_REGIONS;
  const destinationModeOptions =
    config?.destination_modes ?? FALLBACK_DESTINATION_MODES;
  const destinationOptions = config?.destination_options ?? {
    countries: [],
    cities: [],
    airports: [],
  };
  const activeDestinationOptions =
    destinationMode === 'countries'
      ? destinationOptions.countries
      : destinationMode === 'cities'
        ? destinationOptions.cities
        : destinationMode === 'airports'
          ? destinationOptions.airports
          : [];
  const destinations = destinationInput
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
  const fastFlightsEnabled = config?.providers.fast_flights ?? true;
  const serpapiEnabled = config?.providers.serpapi ?? false;
  const aerlingusEnabled = config?.providers.aerlingus ?? true;
  const duffelEnabled = config?.providers.duffel ?? false;

  const resultAirlineOptions = useMemo(() => {
    const values = new Set<string>();
    for (const result of results) {
      if (result.airline_names.length > 0) {
        for (const name of result.airline_names) values.add(name);
      } else {
        for (const code of result.airlines) values.add(code);
      }
    }
    return Array.from(values).sort();
  }, [results]);

  const visibleResults = useMemo(() => {
    return results.filter((result) => {
      if (resultAirline !== 'all') {
        const names =
          result.airline_names.length > 0
            ? result.airline_names
            : result.airlines;
        if (!names.includes(resultAirline)) return false;
      }
      if (resultStops === 'direct' && result.stops !== 0) return false;
      if (resultStops === 'oneplus' && (result.stops ?? 0) < 1) return false;
      const min = resultMinPrice ? Number(resultMinPrice) : null;
      const max = resultMaxPrice ? Number(resultMaxPrice) : null;
      if (min !== null && result.price < min) return false;
      if (max !== null && result.price > max) return false;
      if (
        !timeInWindow(
          result.departure_time,
          resultOutboundTimeFrom,
          resultOutboundTimeTo,
        )
      ) {
        return false;
      }
      if (
        !timeInWindow(
          result.return_time,
          resultReturnTimeFrom,
          resultReturnTimeTo,
        )
      ) {
        return false;
      }
      if (
        resultOutboundDay !== 'all' &&
        weekdayOf(result.departure_date) !== resultOutboundDay
      ) {
        return false;
      }
      if (
        resultReturnDay !== 'all' &&
        (!result.return_date ||
          weekdayOf(result.return_date) !== resultReturnDay)
      ) {
        return false;
      }
      const length = tripLength(result);
      const minLength = resultMinLength ? Number(resultMinLength) : null;
      const maxLength = resultMaxLength ? Number(resultMaxLength) : null;
      if (minLength !== null && (length === null || length < minLength)) {
        return false;
      }
      if (maxLength !== null && (length === null || length > maxLength)) {
        return false;
      }
      return true;
    });
  }, [
    results,
    resultAirline,
    resultStops,
    resultMinPrice,
    resultMaxPrice,
    resultOutboundTimeFrom,
    resultOutboundTimeTo,
    resultReturnTimeFrom,
    resultReturnTimeTo,
    resultOutboundDay,
    resultReturnDay,
    resultMinLength,
    resultMaxLength,
  ]);

  const toggle = (
    list: string[],
    value: string,
    setter: (value: string[]) => void,
  ) => {
    setter(list.includes(value) ? list.filter((item) => item !== value) : [...list, value]);
  };

  const toggleRegion = (value: string) => {
    if (value === ALL_EXCEPT_UK_IE) {
      setRegions(regions.includes(value) ? [] : [value]);
      return;
    }
    if (regions.includes(value)) {
      setRegions(regions.filter((item) => item !== value));
      return;
    }
    setRegions([
      ...regions.filter((item) => item !== ALL_EXCEPT_UK_IE),
      value,
    ]);
  };

  const onHolidayChange = (value: string) => {
    if (!value) {
      setHolidayId('');
      return;
    }
    const holiday = holidays.find((item) => item.id === value);
    if (holiday) applyHoliday(holiday);
  };

  const onCustomStartChange = (value: string) => {
    setHolidayId('');
    setCustomStart(value);
    let nextEnd = customEnd;
    if (value && (!customEnd || customEnd <= value)) {
      nextEnd = addDaysIso(value, Math.max(0, minDays - 1));
      setCustomEnd(nextEnd);
    }
    if (value && nextEnd) {
      clampRangeDatesToWindow(value, nextEnd);
    }
  };

  const onCustomEndChange = (value: string) => {
    const nextEnd =
      customStart && value && value < customStart ? customStart : value;
    setHolidayId('');
    setCustomEnd(nextEnd);
    if (customStart && nextEnd) {
      clampRangeDatesToWindow(customStart, nextEnd);
    }
  };

  const applyRangePreset = (preset: 'week' | 'short') => {
    const anchor = customStart || todayIso();
    const anchorDate = parseISO(anchor);
    const saturdayOffset = (6 - anchorDate.getDay() + 7) % 7;
    const saturday = addDaysIso(anchor, saturdayOffset);

    if (preset === 'week') {
      setRangeDates({
        outStart: saturday,
        outEnd: addDaysIso(saturday, 2),
        retStart: addDaysIso(saturday, 6),
        retEnd: addDaysIso(saturday, 8),
      });
      return;
    }

    setRangeDates({
      outStart: addDaysIso(saturday, -1),
      outEnd: saturday,
      retStart: addDaysIso(saturday, 2),
      retEnd: addDaysIso(saturday, 2),
    });
  };

  const search = async () => {
    setMessage('');
    setNotice('');
    setResultAirline('all');
    setResultStops('any');
    setResultMinPrice('');
    setResultMaxPrice('');
    setResultOutboundTimeFrom('');
    setResultOutboundTimeTo('');
    setResultReturnTimeFrom('');
    setResultReturnTimeTo('');
    setResultOutboundDay('all');
    setResultReturnDay('all');
    setResultMinLength('');
    setResultMaxLength('');

    if (origins.length === 0) {
      setMessage('Select at least one departure airport.');
      return;
    }
    if (destinationMode === 'regions' && regions.length === 0) {
      setMessage('Select at least one destination region.');
      return;
    }
    if (
      destinationMode !== 'regions' &&
      destinationMode !== 'anywhere' &&
      destinations.length === 0
    ) {
      setMessage(
        destinationMode === 'countries'
          ? 'Enter at least one country.'
          : destinationMode === 'cities'
            ? 'Enter at least one city.'
            : 'Enter at least one airport code.',
      );
      return;
    }
    if (!customStart || !customEnd) {
      setMessage('Choose a holiday or supply both custom dates.');
      return;
    }
    if (customEnd < customStart) {
      setMessage('The return date cannot be before the departure date.');
      return;
    }
    if (
      dateMode === 'flexible' &&
      (outboundDays.length === 0 || returnDays.length === 0)
    ) {
      setMessage('Select at least one outbound and return day.');
      return;
    }
    if (
      dateMode === 'range' &&
      (!rangeOutboundStart ||
        !rangeOutboundEnd ||
        !rangeReturnStart ||
        !rangeReturnEnd)
    ) {
      setMessage('Choose both outbound and return date ranges.');
      return;
    }
    if (dateMode === 'range') {
      const windows = [
        {
          outStart: rangeOutboundStart,
          outEnd: rangeOutboundEnd,
          retStart: rangeReturnStart,
          retEnd: rangeReturnEnd,
        },
        ...extraWindows,
      ];
      for (const window of windows) {
        if (window.outEnd < window.outStart || window.retEnd < window.retStart) {
          setMessage('Range end dates cannot be before their start dates.');
          return;
        }
        if (window.retEnd <= window.outStart) {
          setMessage(
            'The return range must end after the outbound range starts.',
          );
          return;
        }
        if (
          window.outStart < customStart ||
          window.outEnd > customEnd ||
          window.retStart < customStart ||
          window.retEnd > customEnd
        ) {
          setMessage('Range dates must be inside the holiday window.');
          return;
        }
      }
    }
    if (!direct && !indirect) {
      setMessage('Select direct, indirect, or both.');
      return;
    }
    if (dateMode === 'flexible' && (minDays < 1 || maxDays < 1)) {
      setMessage('Day limits must be at least 1.');
      return;
    }
    if (dateMode === 'flexible' && maxDays < minDays) {
      setMessage('Maximum days cannot be smaller than minimum days.');
      return;
    }
    if (outboundTimeFrom && outboundTimeTo && outboundTimeFrom > outboundTimeTo) {
      setMessage('Outbound time window cannot start after it ends.');
      return;
    }
    if (returnTimeFrom && returnTimeTo && returnTimeFrom > returnTimeTo) {
      setMessage('Return time window cannot start after it ends.');
      return;
    }

    const request: SearchRequest = {
      origins,
      destination_regions:
        destinationMode === 'regions' ? regions : [ALL_EXCEPT_UK_IE],
      destination_mode: destinationMode,
      destinations,
      holiday: holidayId || null,
      custom_start: customStart || null,
      custom_end: customEnd || null,
      range_outbound_start:
        dateMode === 'range' ? rangeOutboundStart || null : null,
      range_outbound_end:
        dateMode === 'range' ? rangeOutboundEnd || null : null,
      range_return_start:
        dateMode === 'range' ? rangeReturnStart || null : null,
      range_return_end:
        dateMode === 'range' ? rangeReturnEnd || null : null,
      date_windows:
        dateMode === 'range' && extraWindows.length > 0
          ? [
              {
                outbound_start: rangeOutboundStart,
                outbound_end: rangeOutboundEnd,
                return_start: rangeReturnStart,
                return_end: rangeReturnEnd,
              },
              ...extraWindows.map((window) => ({
                outbound_start: window.outStart,
                outbound_end: window.outEnd,
                return_start: window.retStart,
                return_end: window.retEnd,
              })),
            ]
          : [],
      outbound_days: outboundDays.length > 0 ? outboundDays : ['Fri'],
      return_days: returnDays.length > 0 ? returnDays : ['Sun'],
      min_days: dateMode === 'flexible' ? minDays : 1,
      max_days: dateMode === 'flexible' ? maxDays : null,
      max_budget: null,
      min_price: null,
      airlines: [],
      max_stops: null,
      direct,
      indirect,
      sort_by: sortBy,
      date_mode: dateMode,
      search_depth: searchDepth,
      outbound_time_from: outboundTimeFrom || null,
      outbound_time_to: outboundTimeTo || null,
      return_time_from: returnTimeFrom || null,
      return_time_to: returnTimeTo || null,
      provider,
    };

    searchController.current?.abort();
    const controller = new AbortController();
    searchController.current = controller;

    setLoading(true);
    try {
      const data = await searchFlights(request, controller.signal);
      if (controller.signal.aborted) return;
      setResults(data.results);
      setRecommendations(data.recommendations ?? []);
      setRecommendationsTotal(data.recommendations_total);
      setRecommendationsCurrency(data.recommendations_currency);
      setMessage(data.message ?? '');
      setNotice(data.notice ?? '');
      setSource(data.source);
      setProvidersTried(data.providers_tried);
      setProviderStats(data.provider_stats ?? []);
      setCached(data.cached);
    } catch (error) {
      if (controller.signal.aborted) return;
      setResults([]);
      setRecommendations([]);
      setRecommendationsTotal(null);
      setRecommendationsCurrency(null);
      setSource(null);
      setProvidersTried([]);
      setProviderStats([]);
      setCached(false);
      if (error instanceof TypeError) {
        setMessage(
          'Could not reach the backend. Check that the API is running and try again.',
        );
      } else {
        setMessage(error instanceof Error ? error.message : 'Search failed.');
      }
    } finally {
      if (searchController.current === controller) {
        searchController.current = null;
        setLoading(false);
      }
    }
  };

  return (
    <main className="min-h-screen bg-gradient-to-br from-sky-50 via-white to-emerald-50 p-4 md:p-8">
      <div className="mx-auto max-w-7xl">
        <header className="mb-8 flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
          <div>
                                                <svg
              viewBox="0 0 580 180"
              className="h-28 w-auto max-w-full drop-shadow-sm"
              role="img"
              aria-label="EoinAir cartoon airplane logo"
            >
              <defs>
                <linearGradient id="cartoon-body" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0%" stopColor="#fde68a" />
                  <stop offset="100%" stopColor="#fb923c" />
                </linearGradient>
                <linearGradient id="cartoon-wing" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0%" stopColor="#7dd3fc" />
                  <stop offset="100%" stopColor="#2563eb" />
                </linearGradient>
              </defs>

              <path d="M82 64 L112 28 L162 28 L140 64 Z" fill="#f87171" stroke="#0f172a" strokeWidth="5" strokeLinejoin="round" />
              <path d="M82 116 L112 152 L162 152 L140 116 Z" fill="#f87171" stroke="#0f172a" strokeWidth="5" strokeLinejoin="round" />

              <path d="M175 76 L255 38 L335 38 L298 76 Z" fill="url(#cartoon-wing)" stroke="#0f172a" strokeWidth="5" strokeLinejoin="round" />
              <path d="M175 104 L255 142 L335 142 L298 104 Z" fill="url(#cartoon-wing)" stroke="#0f172a" strokeWidth="5" strokeLinejoin="round" />

              <rect x="62" y="62" width="290" height="56" rx="28" fill="url(#cartoon-body)" stroke="#0f172a" strokeWidth="5" />
              <ellipse cx="355" cy="90" rx="48" ry="30" fill="url(#cartoon-body)" stroke="#0f172a" strokeWidth="5" />

              <circle cx="145" cy="90" r="14" fill="#ffffff" stroke="#0f172a" strokeWidth="4" />
              <circle cx="200" cy="90" r="14" fill="#ffffff" stroke="#0f172a" strokeWidth="4" />
              <circle cx="255" cy="90" r="14" fill="#ffffff" stroke="#0f172a" strokeWidth="4" />

              <circle cx="141" cy="85" r="4" fill="#0f172a" />
              <circle cx="196" cy="85" r="4" fill="#0f172a" />
              <path d="M140 95 Q145 100 150 95" fill="none" stroke="#f43f5e" strokeWidth="3" strokeLinecap="round" />
              <path d="M195 95 Q200 100 205 95" fill="none" stroke="#f43f5e" strokeWidth="3" strokeLinecap="round" />
              <path d="M168 78 C173 72 181 72 186 78" fill="none" stroke="#f43f5e" strokeWidth="3" strokeLinecap="round" />

              <circle cx="338" cy="80" r="11" fill="#ffffff" stroke="#0f172a" strokeWidth="4" />
              <circle cx="372" cy="80" r="11" fill="#ffffff" stroke="#0f172a" strokeWidth="4" />
              <circle cx="338" cy="80" r="5" fill="#0f172a" />
              <circle cx="372" cy="80" r="5" fill="#0f172a" />
              <path d="M340 95 Q355 108 370 95" fill="none" stroke="#0f172a" strokeWidth="4" strokeLinecap="round" />

              <circle cx="395" cy="90" r="9" fill="#f8fafc" stroke="#0f172a" strokeWidth="4" />
              <path d="M395 81 L395 99" stroke="#0f172a" strokeWidth="4" strokeLinecap="round" />
              <path d="M386 90 L404 90" stroke="#0f172a" strokeWidth="4" strokeLinecap="round" />

              <text x="420" y="100" fontFamily="Arial, sans-serif" fontSize="46" fontWeight="900" fill="#0f172a">
                EoinAir
              </text>
              <text x="422" y="124" fontFamily="Arial, sans-serif" fontSize="13" fontWeight="800" fill="#475569">
                holiday flights
              </text>
            </svg>
            <p className="text-slate-500">
              Irish school-holiday flight finder
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="rounded-full bg-white px-4 py-2 shadow ring-1 ring-slate-200">
              Source: <span className="font-semibold text-sky-600">{source ?? 'not searched'}</span>
            </span>
            {providersTried.length > 0 && (
              <span className="rounded-full bg-white px-4 py-2 text-slate-500 shadow ring-1 ring-slate-200">
                Tried: {providersTried.join(' → ')}
              </span>
            )}
            {cached && (
              <span className="rounded-full bg-amber-50 px-4 py-2 text-amber-700 ring-1 ring-amber-100">
                Cached
              </span>
            )}
            {providerStats.length > 0 && (
              <span className="rounded-full bg-white px-4 py-2 text-xs text-slate-500 shadow ring-1 ring-slate-200">
                {providerStats
                  .map(
                    (stat) =>
                      `${stat.provider} ${stat.results} (${stat.seconds.toFixed(1)}s)`,
                  )
                  .join(' · ')}
              </span>
            )}
          </div>
        </header>

        <div className="grid gap-6 lg:grid-cols-3">
          <section className="rounded-2xl bg-white p-5 shadow-lg ring-1 ring-slate-100">
            <h2 className="mb-4 text-lg font-bold text-slate-800">Search setup</h2>

            <label className="block text-sm font-medium text-slate-600">
              Provider
              <select
                className="mt-1 w-full rounded-lg border border-slate-200 p-2"
                value={provider}
                onChange={(event) => setProvider(event.target.value as Provider)}
              >
                <option value="auto">Auto (merge all sources)</option>
                <option value="google_flights">Google Flights (free, swoop)</option>
                <option value="fast_flights" disabled={!fastFlightsEnabled}>
                  fast-flights (free, Google)
                </option>
                <option value="ryanair">Ryanair</option>
                <option value="easyjet">easyJet (open-source, needs cookies)</option>
                <option value="aerlingus" disabled={!aerlingusEnabled}>
                  Aer Lingus {aerlingusEnabled ? '' : '(unavailable)'}
                </option>
                <option value="swoop">swoop (legacy deals)</option>
                <option value="serpapi" disabled={!serpapiEnabled}>
                  SerpApi {serpapiEnabled ? '' : '(no key)'}
                </option>
                <option value="duffel" disabled={!duffelEnabled}>
                  Duffel {duffelEnabled ? '' : '(no key)'}
                </option>
              </select>
            </label>
            <p className="mt-1 text-xs text-slate-500">
              Auto merges Google Flights, Ryanair, Aer Lingus, easyJet when cookies are configured, SerpApi Google Travel Explore, and Duffel when configured; fast-flights is used automatically when you filter by return time. easyJet needs EASYJET_COOKIES from a real browser session.
            </p>
            <p className="mt-1 text-xs text-slate-500">
              Aer Lingus Sputnik returns direct-only fares without departure times.
            </p>

            <div className="mt-4">
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm font-medium text-slate-600">Holiday</p>
                <button
                  type="button"
                  onClick={() => setHolidayId('')}
                  className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                    holidayId === ''
                      ? 'bg-sky-600 text-white'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                  }`}
                >
                  Custom dates
                </button>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                Upcoming holidays are grouped by start year; past holidays are hidden.
              </p>
              {holidaysLoading && (
                <p className="mt-2 text-xs text-slate-500">Loading holidays…</p>
              )}
              {holidayError && (
                <div className="mt-2 flex items-start justify-between gap-2 rounded-lg bg-rose-50 p-2 text-xs text-rose-700">
                  <span>{holidayError}</span>
                  <button
                    type="button"
                    className="shrink-0 font-semibold underline"
                    onClick={() => {
                      setHolidaysLoading(true);
                      setHolidayReload((value) => value + 1);
                    }}
                  >
                    Retry
                  </button>
                </div>
              )}
              {!holidaysLoading && !holidayError && holidayGroups.length === 0 && (
                <p className="mt-2 text-xs text-slate-500">
                  No upcoming holidays found in the data file.
                </p>
              )}
              <div className="mt-3 space-y-4">
                {holidayGroups.map(([year, items]) => (
                  <div key={year}>
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                      {year}
                    </p>
                    <div className="mt-2 grid gap-2 sm:grid-cols-2">
                      {items.map((holiday) => {
                        const active = holiday.id === holidayId;
                        return (
                          <button
                            key={holiday.id}
                            type="button"
                            onClick={() => onHolidayChange(holiday.id)}
                            className={`rounded-xl border p-3 text-left transition ${
                              active
                                ? 'border-sky-500 bg-sky-50 ring-1 ring-sky-200'
                                : 'border-slate-200 bg-white hover:border-sky-300 hover:bg-sky-50/50'
                            }`}
                          >
                            <span className="block text-sm font-semibold text-slate-800">
                              {holiday.name}
                            </span>
                            <span className="mt-1 block text-xs text-slate-500">
                              {formatDateLong(holiday.start)} –{' '}
                              {formatDateLong(holiday.end)}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {selectedHoliday?.note && (
              <p className="mt-2 text-xs text-slate-500">{selectedHoliday.note}</p>
            )}

            <div className="mt-4 rounded-xl bg-slate-50 p-3">
              <p className="text-sm font-medium text-slate-600">Date mode</p>
              <div className="mt-2 flex flex-wrap gap-2">
                <Chip
                  active={dateMode === 'flexible'}
                  onClick={() => setDateMode('flexible')}
                >
                  Flexible dates
                </Chip>
                <Chip
                  active={dateMode === 'exact'}
                  onClick={() => setDateMode('exact')}
                >
                  Exact dates
                </Chip>
                <Chip
                  active={dateMode === 'range'}
                  onClick={() => {
                    setDateMode('range');
                    if (
                      customStart &&
                      customEnd &&
                      !rangeOutboundStart &&
                      !rangeOutboundEnd &&
                      !rangeReturnStart &&
                      !rangeReturnEnd
                    ) {
                      setRangeDates(defaultRangeDates(customStart, customEnd));
                    }
                  }}
                >
                  Date range
                </Chip>
              </div>
              <p className="mt-2 text-xs text-slate-500">
                {dateMode === 'exact'
                  ? 'Only the exact outbound and return dates above are searched.'
                  : dateMode === 'range'
                    ? 'Searches every outbound date against every return date in each date window.'
                    : 'Searches your selected weekdays between the holiday dates.'}
              </p>

              {(dateMode === 'exact' || dateMode === 'flexible') && (
                <div className="mt-3 grid grid-cols-2 gap-2">
                  <label className="text-xs font-medium text-slate-500">
                    {dateMode === 'exact' ? 'Outbound date' : 'Window start'}
                    <div className="mt-1 flex items-center gap-1">
                      <button
                        type="button"
                        className="rounded-lg border border-slate-200 px-2 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100"
                        onClick={() => onCustomStartChange(shiftDate(customStart, -1))}
                        disabled={!customStart}
                      >
                        −
                      </button>
                      <input
                        type="date"
                        className="min-w-0 flex-1 rounded-lg border border-slate-200 p-2 text-sm"
                        value={customStart}
                        onChange={(event) => onCustomStartChange(event.target.value)}
                      />
                      <button
                        type="button"
                        className="rounded-lg border border-slate-200 px-2 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100"
                        onClick={() => onCustomStartChange(shiftDate(customStart, 1))}
                        disabled={!customStart}
                      >
                        +
                      </button>
                    </div>
                    {customStart && (
                      <p className="mt-1 text-xs text-slate-500">
                        {format(parseISO(customStart), 'EEE d MMM')}
                      </p>
                    )}
                  </label>
                  <label className="text-xs font-medium text-slate-500">
                    {dateMode === 'exact' ? 'Return date' : 'Window end'}
                    <div className="mt-1 flex items-center gap-1">
                      <button
                        type="button"
                        className="rounded-lg border border-slate-200 px-2 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100"
                        onClick={() => {
                          const next = shiftDate(customEnd || customStart, -1);
                          onCustomEndChange(
                            customStart && next < customStart ? customStart : next,
                          );
                        }}
                        disabled={!customEnd}
                      >
                        −
                      </button>
                      <input
                        type="date"
                        className="min-w-0 flex-1 rounded-lg border border-slate-200 p-2 text-sm"
                        value={customEnd}
                        onChange={(event) => onCustomEndChange(event.target.value)}
                      />
                      <button
                        type="button"
                        className="rounded-lg border border-slate-200 px-2 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100"
                        onClick={() =>
                          onCustomEndChange(shiftDate(customEnd || customStart, 1))
                        }
                        disabled={!customEnd}
                      >
                        +
                      </button>
                    </div>
                    {customEnd && (
                      <p className="mt-1 text-xs text-slate-500">
                        {format(parseISO(customEnd), 'EEE d MMM')}
                      </p>
                    )}
                  </label>
                </div>
              )}

              {dateMode === 'range' && (
                <div className="mt-3 rounded-xl border border-slate-200 bg-white p-3">
                  <div className="flex flex-wrap gap-2">
                    <Chip active={false} onClick={() => applyRangePreset('week')}>
                      Sat-Mon out, Fri-Sun back
                    </Chip>
                    <Chip active={false} onClick={() => applyRangePreset('short')}>
                      Fri-Sat out, Mon back
                    </Chip>
                  </div>
                  <div className="mt-3 grid grid-cols-2 gap-2">
                    <DateField
                      label="Outbound from"
                      value={rangeOutboundStart}
                      onChange={(value) =>
                        setRangeDates({
                          outStart: value,
                          outEnd: rangeOutboundEnd,
                          retStart: rangeReturnStart,
                          retEnd: rangeReturnEnd,
                        })
                      }
                    />
                    <DateField
                      label="Outbound to"
                      value={rangeOutboundEnd}
                      onChange={(value) =>
                        setRangeDates({
                          outStart: rangeOutboundStart,
                          outEnd: value,
                          retStart: rangeReturnStart,
                          retEnd: rangeReturnEnd,
                        })
                      }
                    />
                    <DateField
                      label="Return from"
                      value={rangeReturnStart}
                      onChange={(value) =>
                        setRangeDates({
                          outStart: rangeOutboundStart,
                          outEnd: rangeOutboundEnd,
                          retStart: value,
                          retEnd: rangeReturnEnd,
                        })
                      }
                    />
                    <DateField
                      label="Return to"
                      value={rangeReturnEnd}
                      onChange={(value) =>
                        setRangeDates({
                          outStart: rangeOutboundStart,
                          outEnd: rangeOutboundEnd,
                          retStart: rangeReturnStart,
                          retEnd: value,
                        })
                      }
                    />
                  </div>

                  {extraWindows.map((window, index) => (
                    <div
                      key={index}
                      className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-2"
                    >
                      <div className="flex items-center justify-between">
                        <p className="text-xs font-semibold text-slate-600">
                          Date window {index + 2}
                        </p>
                        <button
                          type="button"
                          className="text-xs font-semibold text-rose-600"
                          onClick={() => removeDateWindow(index)}
                        >
                          Remove
                        </button>
                      </div>
                      <div className="mt-2 grid grid-cols-2 gap-2">
                        <DateField
                          label="Outbound from"
                          value={window.outStart}
                          onChange={(value) =>
                            updateDateWindow(index, {
                              ...window,
                              outStart: value,
                            })
                          }
                        />
                        <DateField
                          label="Outbound to"
                          value={window.outEnd}
                          onChange={(value) =>
                            updateDateWindow(index, {
                              ...window,
                              outEnd: value,
                            })
                          }
                        />
                        <DateField
                          label="Return from"
                          value={window.retStart}
                          onChange={(value) =>
                            updateDateWindow(index, {
                              ...window,
                              retStart: value,
                            })
                          }
                        />
                        <DateField
                          label="Return to"
                          value={window.retEnd}
                          onChange={(value) =>
                            updateDateWindow(index, {
                              ...window,
                              retEnd: value,
                            })
                          }
                        />
                      </div>
                    </div>
                  ))}

                  <button
                    type="button"
                    onClick={addDateWindow}
                    className="mt-3 w-full rounded-lg border border-dashed border-sky-300 px-3 py-2 text-xs font-semibold text-sky-600 hover:bg-sky-50"
                  >
                    + Add another date window
                  </button>
                  <p className="mt-2 text-xs text-slate-500">
                    All range dates must sit inside the holiday or custom window above.
                    Add more windows to search several separate date ranges in one go.
                  </p>
                </div>
              )}

              <div className="mt-3 rounded-xl border border-slate-200 bg-white p-3">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-medium text-slate-600">Times (optional)</p>
                  <button
                    type="button"
                    className="text-xs font-semibold text-sky-600"
                    onClick={() => {
                      setOutboundTimeFrom('');
                      setOutboundTimeTo('');
                      setReturnTimeFrom('');
                      setReturnTimeTo('');
                    }}
                  >
                    Clear
                  </button>
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <label className="text-xs text-slate-500">
                    Out from
                    <input
                      type="time"
                      step={1800}
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2"
                      value={outboundTimeFrom}
                      onChange={(event) => setOutboundTimeFrom(event.target.value)}
                    />
                  </label>
                  <label className="text-xs text-slate-500">
                    Out to
                    <input
                      type="time"
                      step={1800}
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2"
                      value={outboundTimeTo}
                      onChange={(event) => setOutboundTimeTo(event.target.value)}
                    />
                  </label>
                  <label className="text-xs text-slate-500">
                    Return from
                    <input
                      type="time"
                      step={1800}
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2"
                      value={returnTimeFrom}
                      onChange={(event) => setReturnTimeFrom(event.target.value)}
                    />
                  </label>
                  <label className="text-xs text-slate-500">
                    Return to
                    <input
                      type="time"
                      step={1800}
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2"
                      value={returnTimeTo}
                      onChange={(event) => setReturnTimeTo(event.target.value)}
                    />
                  </label>
                </div>
              </div>
              <p className="mt-3 text-sm font-medium text-slate-600">Search depth</p>
              <div className="mt-2 flex flex-wrap gap-2">
                <Chip
                  active={searchDepth === 'fast'}
                  onClick={() => setSearchDepth('fast')}
                >
                  Fast
                </Chip>
                <Chip
                  active={searchDepth === 'thorough'}
                  onClick={() => setSearchDepth('thorough')}
                >
                  Thorough
                </Chip>
                <Chip
                  active={searchDepth === 'max'}
                  onClick={() => setSearchDepth('max')}
                >
                  All routes
                </Chip>
              </div>
              <p className="mt-2 text-xs text-slate-500">
                {searchDepth === 'fast'
                  ? 'Fast: checks the most popular destinations and one date pair per route. Quickest option.'
                  : searchDepth === 'thorough'
                    ? 'Thorough (default): checks more destinations and rotates through several date pairs. Broader, but slower.'
                    : 'All routes: discovers every known route from the selected origins, including Ryanair route data. Slowest and may be rate-limited.'}
              </p>
            </div>

            <div className="mt-5">
              <div className="flex items-center justify-between">
                <p className="text-sm font-medium text-slate-600">Origins</p>
                <button
                  type="button"
                  className="text-xs font-semibold text-sky-600"
                  onClick={() => setOrigins(originOptions.map((origin) => origin.code))}
                >
                  Select all
                </button>
              </div>
              <div className="mt-2 flex flex-wrap gap-2">
                {originOptions.map((origin) => (
                  <Chip
                    key={origin.code}
                    active={origins.includes(origin.code)}
                    onClick={() => toggle(origins, origin.code, setOrigins)}
                  >
                    {origin.label}
                  </Chip>
                ))}
              </div>
            </div>

            <div className="mt-5">
              <p className="text-sm font-medium text-slate-600">Destinations</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {destinationModeOptions.map((mode) => (
                  <Chip
                    key={mode.id}
                    active={destinationMode === mode.id}
                    onClick={() => setDestinationMode(mode.id)}
                  >
                    {mode.label}
                  </Chip>
                ))}
              </div>

              {destinationMode === 'regions' && (
                <>
                  <div className="mt-3 flex items-center justify-between">
                    <p className="text-xs font-medium text-slate-500">Regions</p>
                    <button
                      type="button"
                      className="text-xs font-semibold text-sky-600"
                      onClick={() => setRegions([ALL_EXCEPT_UK_IE])}
                    >
                      Select all
                    </button>
                  </div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {regionOptions.map((region) => (
                      <Chip
                        key={region.id}
                        active={regions.includes(region.id)}
                        onClick={() => toggleRegion(region.id)}
                      >
                        {region.label}
                      </Chip>
                    ))}
                  </div>
                </>
              )}

              {(destinationMode === 'countries' ||
                destinationMode === 'cities' ||
                destinationMode === 'airports') && (
                <>
                  <label className="mt-3 block text-xs font-medium text-slate-500">
                    {destinationMode === 'countries'
                      ? 'Countries (comma separated)'
                      : destinationMode === 'cities'
                        ? 'Cities (comma separated)'
                        : 'Airport codes (comma separated)'}
                    <input
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={destinationInput}
                      onChange={(event) => setDestinationInput(event.target.value)}
                      placeholder={
                        destinationMode === 'countries'
                          ? 'Japan, Thailand, Singapore'
                          : destinationMode === 'cities'
                            ? 'Tokyo, Bangkok, Singapore'
                            : 'NRT, HND, BKK'
                      }
                    />
                  </label>
                  {activeDestinationOptions.length > 0 && (
                    <div className="mt-2 max-h-40 overflow-y-auto rounded-lg border border-slate-100 bg-slate-50 p-2">
                      <div className="flex flex-wrap gap-1">
                        {activeDestinationOptions.slice(0, 80).map((option) => (
                          <button
                            key={option.code}
                            type="button"
                            onClick={() => toggleDestination(option.code)}
                            className={`rounded-full px-2 py-1 text-xs font-medium transition ${
                              destinations.includes(option.code)
                                ? 'bg-sky-600 text-white'
                                : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100'
                            }`}
                          >
                            {option.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  <p className="mt-2 text-xs text-slate-500">
                    Type exact names or codes. Country names and ISO codes work;
                    city names match airports in that city.
                  </p>
                </>
              )}

              {destinationMode === 'anywhere' && (
                <p className="mt-3 rounded-lg bg-slate-50 p-2 text-xs text-slate-500">
                  Anywhere searches the route universe from your selected
                  origins without a destination region filter.
                </p>
              )}
            </div>
          </section>

          <section className="rounded-2xl bg-white p-5 shadow-lg ring-1 ring-slate-100">
            <h2 className="mb-4 text-lg font-bold text-slate-800">Filters</h2>

            {dateMode === 'flexible' && (
              <>
                <div className="flex items-center justify-between">
                  <p className="text-sm font-medium text-slate-600">Outbound days</p>
                  <button
                    type="button"
                    className="text-xs font-semibold text-sky-600"
                    onClick={() => setOutboundDays([...DAYS])}
                  >
                    All days
                  </button>
                </div>
                <div className="mt-2 flex flex-wrap gap-2">
                  {DAYS.map((day) => (
                    <Chip
                      key={day}
                      active={outboundDays.includes(day)}
                      onClick={() => toggle(outboundDays, day, setOutboundDays)}
                    >
                      {day}
                    </Chip>
                  ))}
                </div>

                <div className="mt-4 flex items-center justify-between">
                  <p className="text-sm font-medium text-slate-600">Return days</p>
                  <button
                    type="button"
                    className="text-xs font-semibold text-sky-600"
                    onClick={() => setReturnDays([...DAYS])}
                  >
                    All days
                  </button>
                </div>
                <div className="mt-2 flex flex-wrap gap-2">
                  {DAYS.map((day) => (
                    <Chip
                      key={day}
                      active={returnDays.includes(day)}
                      onClick={() => toggle(returnDays, day, setReturnDays)}
                    >
                      {day}
                    </Chip>
                  ))}
                </div>
              </>
            )}

            {dateMode === 'flexible' && (isSummer || isEaster) && (
              <div className="mt-4 rounded-xl bg-slate-50 p-3">
                <p className="text-sm font-medium text-slate-600">Trip length</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {(isSummer
                    ? [
                        { label: '5 days', min: 5, max: 5 },
                        { label: '5 days-3 weeks', min: 5, max: 21 },
                        { label: '7-10 days', min: 7, max: 10 },
                        { label: '11-14 days', min: 11, max: 14 },
                        { label: '14-20 days', min: 14, max: 20 },
                      ]
                    : [
                        { label: '5-7 days', min: 5, max: 7 },
                        { label: '7-14 days', min: 7, max: 14 },
                      ]
                  ).map((preset) => (
                    <Chip
                      key={preset.label}
                      active={minDays === preset.min && maxDays === preset.max}
                      onClick={() => {
                        setMinDays(preset.min);
                        setMaxDays(preset.max);
                      }}
                    >
                      {preset.label}
                    </Chip>
                  ))}
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  Teachers: pick the holiday window, choose all days, and use
                  5 days-3 weeks for any trip inside it.
                </p>
                {isSummer && (
                  <>
                    <p className="mt-3 text-sm font-medium text-slate-600">Month</p>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {[
                        { label: 'All summer', month: null },
                        { label: 'June', month: 5 },
                        { label: 'July', month: 6 },
                        { label: 'August', month: 7 },
                      ].map((item) => (
                        <Chip
                          key={item.label}
                          active={
                            item.month === null
                              ? !customStart ||
                                customStart === selectedHoliday?.start
                              : customStart.startsWith(
                                  `${selectedHoliday?.start.slice(0, 4)}-${String(item.month + 1).padStart(2, '0')}`,
                                )
                          }
                          onClick={() => {
                            if (item.month === null) {
                              if (selectedHoliday) applyHoliday(selectedHoliday);
                              return;
                            }
                            const year = selectedHoliday
                              ? parseISO(selectedHoliday.start).getFullYear()
                              : new Date().getFullYear();
                            const start = new Date(year, item.month, 1);
                            const end = new Date(year, item.month + 1, 0);
                            setHolidayId(selectedHoliday?.id ?? '');
                            setCustomStart(format(start, 'yyyy-MM-dd'));
                            setCustomEnd(format(end, 'yyyy-MM-dd'));
                          }}
                        >
                          {item.label}
                        </Chip>
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}

            {dateMode === 'flexible' && (
              <div className="mt-4 grid grid-cols-2 gap-3">
                <label className="text-sm text-slate-600">
                  Min days
                <input
                  type="number"
                  min={1}
                  max={60}
                  disabled={dateMode !== 'flexible'}
                  className="mt-1 w-full rounded-lg border border-slate-200 p-2 disabled:bg-slate-100 disabled:text-slate-400"
                  value={minDays}
                  onChange={(event) => setMinDays(Number(event.target.value))}
                />
              </label>
              <label className="text-sm text-slate-600">
                Max days
                <input
                  type="number"
                  min={1}
                  max={60}
                  disabled={dateMode !== 'flexible'}
                  className="mt-1 w-full rounded-lg border border-slate-200 p-2 disabled:bg-slate-100 disabled:text-slate-400"
                  value={maxDays}
                  onChange={(event) => setMaxDays(Number(event.target.value))}
                />
              </label>
            </div>
            )}
            <label className="text-sm text-slate-600">
              Sort by
                <select
                  className="mt-1 w-full rounded-lg border border-slate-200 p-2"
                  value={sortBy}
                  onChange={(event) =>
                    setSortBy(event.target.value as 'cheapest' | 'duration' | 'earliest' | 'latest')
                  }
                >
                  <option value="cheapest">Cheapest</option>
                  <option value="duration">Shortest</option>
                  <option value="earliest">Earliest</option>
                  <option value="latest">Latest</option>
                </select>
              </label>

            <div className="mt-4 flex flex-wrap gap-4 text-sm text-slate-600">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={direct}
                  onChange={(event) => setDirect(event.target.checked)}
                />
                Direct
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={indirect}
                  onChange={(event) => setIndirect(event.target.checked)}
                />
                Indirect
              </label>
            </div>


            <button
              type="button"
              onClick={search}
              disabled={loading}
              className="mt-6 w-full rounded-xl bg-slate-900 py-3 font-semibold text-white transition hover:bg-sky-600 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? 'Searching…' : 'Search flights'}
            </button>
          </section>

          <section className="rounded-2xl bg-white p-5 shadow-lg ring-1 ring-slate-100">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-bold text-slate-800">Results</h2>
              <span className="rounded-full bg-slate-100 px-3 py-1 text-sm text-slate-600">
                {visibleResults.length}
                {visibleResults.length !== results.length ? ` / ${results.length}` : ''}
              </span>
            </div>

            {recommendations.length > 0 &&
              (recommendations.length > 1 ||
                results.length > recommendations.length) && (
                <div className="mb-4 rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <h3 className="text-sm font-bold text-emerald-900">
                      Recommended trips
                    </h3>
                    <span className="text-xs font-medium text-emerald-700">
                      Best value per destination
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-emerald-800">
                    Each recommendation is a separate round trip and returns to
                    its departure airport. The cheapest selected origin is chosen
                    for each destination.
                  </p>
                  {recommendationsTotal !== null && (
                    <p className="mt-2 text-sm font-semibold text-emerald-900">
                      {recommendations.length} recommended trip
                      {recommendations.length === 1 ? '' : 's'} from{' '}
                      {formatCurrency(recommendationsTotal)}{' '}
                      {recommendationsCurrency ?? 'EUR'} total
                    </p>
                  )}
                  <div className="mt-3 space-y-2">
                    {recommendations.map((result, index) => (
                      <ResultCard
                        key={`rec-${result.origin}-${result.destination}-${result.departure_date}-${index}`}
                        result={result}
                      />
                    ))}
                  </div>
                </div>
              )}

            {results.length > 0 && (
              <div className="mb-3 grid gap-2 rounded-xl bg-slate-50 p-3 text-sm">
                <div className="grid grid-cols-2 gap-2">
                  <label className="text-xs font-medium text-slate-500">
                    Airline
                    <select
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={resultAirline}
                      onChange={(event) => setResultAirline(event.target.value)}
                    >
                      <option value="all">All airlines</option>
                      {resultAirlineOptions.map((airline) => (
                        <option key={airline} value={airline}>
                          {airline}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="text-xs font-medium text-slate-500">
                    Stops
                    <select
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={resultStops}
                      onChange={(event) =>
                        setResultStops(
                          event.target.value as 'any' | 'direct' | 'oneplus',
                        )
                      }
                    >
                      <option value="any">Any stops</option>
                      <option value="direct">Direct only</option>
                      <option value="oneplus">1+ stops</option>
                    </select>
                  </label>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <label className="text-xs font-medium text-slate-500">
                    Min price
                    <input
                      type="number"
                      min={0}
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={resultMinPrice}
                      onChange={(event) => setResultMinPrice(event.target.value)}
                      placeholder="0"
                    />
                  </label>
                  <label className="text-xs font-medium text-slate-500">
                    Max price
                    <input
                      type="number"
                      min={0}
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={resultMaxPrice}
                      onChange={(event) => setResultMaxPrice(event.target.value)}
                      placeholder="Any"
                    />
                  </label>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <label className="text-xs font-medium text-slate-500">
                    Outbound after
                    <input
                      type="time"
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={resultOutboundTimeFrom}
                      onChange={(event) =>
                        setResultOutboundTimeFrom(event.target.value)
                      }
                    />
                  </label>
                  <label className="text-xs font-medium text-slate-500">
                    Outbound before
                    <input
                      type="time"
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={resultOutboundTimeTo}
                      onChange={(event) =>
                        setResultOutboundTimeTo(event.target.value)
                      }
                    />
                  </label>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <label className="text-xs font-medium text-slate-500">
                    Return after
                    <input
                      type="time"
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={resultReturnTimeFrom}
                      onChange={(event) =>
                        setResultReturnTimeFrom(event.target.value)
                      }
                    />
                  </label>
                  <label className="text-xs font-medium text-slate-500">
                    Return before
                    <input
                      type="time"
                      className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                      value={resultReturnTimeTo}
                      onChange={(event) =>
                        setResultReturnTimeTo(event.target.value)
                      }
                    />
                  </label>
                </div>
                {dateMode !== 'exact' && (
                  <>
                    <div className="grid grid-cols-2 gap-2">
                      <label className="text-xs font-medium text-slate-500">
                        Outbound day
                        <select
                          className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                          value={resultOutboundDay}
                          onChange={(event) =>
                            setResultOutboundDay(event.target.value)
                          }
                        >
                          <option value="all">Any day</option>
                          {DAYS.map((day) => (
                            <option key={day} value={day}>
                              {day}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="text-xs font-medium text-slate-500">
                        Return day
                        <select
                          className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                          value={resultReturnDay}
                          onChange={(event) =>
                            setResultReturnDay(event.target.value)
                          }
                        >
                          <option value="all">Any day</option>
                          {DAYS.map((day) => (
                            <option key={day} value={day}>
                              {day}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <label className="text-xs font-medium text-slate-500">
                        Min length (days)
                        <input
                          type="number"
                          min={1}
                          className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                          value={resultMinLength}
                          onChange={(event) =>
                            setResultMinLength(event.target.value)
                          }
                          placeholder="Any"
                        />
                      </label>
                      <label className="text-xs font-medium text-slate-500">
                        Max length (days)
                        <input
                          type="number"
                          min={1}
                          className="mt-1 w-full rounded-lg border border-slate-200 p-2 text-sm"
                          value={resultMaxLength}
                          onChange={(event) =>
                            setResultMaxLength(event.target.value)
                          }
                          placeholder="Any"
                        />
                      </label>
                    </div>
                  </>
                )}
              </div>
            )}

            {notice && (
              <p className="mb-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-800">
                {notice}
              </p>
            )}
            {message && (
              <p className="mb-3 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">
                {message}
              </p>
            )}

            <div className="max-h-[70vh] space-y-3 overflow-y-auto pr-1">
              {visibleResults.map((result, index) => (
                <ResultCard
                  key={`${result.origin}-${result.destination}-${result.departure_date}-${result.return_date}-${index}`}
                  result={result}
                />
              ))}
              {!loading && results.length === 0 && (
                <p className="text-sm text-slate-400">
                  No results yet. Choose a holiday and run a search.
                </p>
              )}
            </div>
          </section>
        </div>
      </div>
    </main>
  );
}
