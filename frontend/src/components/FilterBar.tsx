import { Layers, RotateCcw, SlidersHorizontal } from 'lucide-react';
import type {
  FilterState,
  MapLayer,
  MetricType,
  PhaseFilter,
  RankByType,
  SideFilter,
  WeaponClassFilter,
} from '@/types/api';
import { DEFAULT_FILTERS } from '@/types/api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Slider } from '@/components/ui/slider';
import { Switch } from '@/components/ui/switch';

interface FilterBarProps {
  filters: FilterState;
  onChange: (patch: Partial<FilterState>) => void;
  onResetAdvanced: () => void;
  layers: MapLayer[];
}

const SIDE_OPTIONS: { value: SideFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'CT', label: 'CT' },
  { value: 'T', label: 'T' },
];

const METRIC_OPTIONS: { value: MetricType; label: string }[] = [
  { value: 'kd', label: 'K/D' },
  { value: 'kda', label: 'KDA' },
  { value: 'win_rate', label: 'Win %' },
  { value: 'held', label: 'Most Held' },
];

const RANK_OPTIONS: { value: RankByType; label: string }[] = [
  { value: 'volume', label: 'Volume' },
  { value: 'kd', label: 'K/D' },
  { value: 'kda', label: 'KDA' },
  { value: 'held', label: 'Held' },
];

function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onSelect,
  activeClass,
}: {
  label?: string;
  value: T;
  options: { value: T; label: string }[];
  onSelect: (v: T) => void;
  activeClass?: (v: T) => string;
}) {
  return (
    <div className="flex shrink-0 items-center gap-1.5">
      {label && (
        <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
          {label}
        </span>
      )}
      <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950/75 p-0.5">
        {options.map((opt) => {
          const active = opt.value === value;
          return (
            <button
              key={opt.value}
              type="button"
              onClick={() => onSelect(opt.value)}
              className={cn(
                'rounded-md px-2 py-1 text-[11px] font-medium transition-all whitespace-nowrap',
                active
                  ? activeClass?.(opt.value) ??
                      'bg-slate-700/90 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              )}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function FilterBar({ filters, onChange, onResetAdvanced, layers }: FilterBarProps) {
  const showLayerToggle = layers.length > 1;
  const advancedModified =
    filters.maxHoldRadius !== DEFAULT_FILTERS.maxHoldRadius ||
    filters.minHoldSeconds !== DEFAULT_FILTERS.minHoldSeconds ||
    filters.sigmaUnits !== DEFAULT_FILTERS.sigmaUnits ||
    filters.minDuels !== DEFAULT_FILTERS.minDuels ||
    Math.abs(filters.overlayOpacity - DEFAULT_FILTERS.overlayOpacity) > 0.01 ||
    filters.excludeFlashed !== DEFAULT_FILTERS.excludeFlashed ||
    filters.excludeSmoke !== DEFAULT_FILTERS.excludeSmoke ||
    filters.showAllDuelLines !== DEFAULT_FILTERS.showAllDuelLines;

  return (
    <div className="relative z-20 flex shrink-0 items-center justify-between gap-2.5 border-b border-slate-800/80 bg-[#0d1322]/90 px-3 py-1.5 backdrop-blur-md">
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2.5 gap-y-1.5">
        {showLayerToggle && (
          <>
            <div className="flex shrink-0 items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 text-amber-400" />
              <div className="inline-flex rounded-lg border border-amber-500/25 bg-slate-950/80 p-0.5">
                {layers.map((l) => {
                  const active = filters.layer === l.id;
                  return (
                    <button
                      key={l.id}
                      type="button"
                      onClick={() => onChange({ layer: l.id })}
                      className={cn(
                        'rounded-md px-2 py-1 text-[11px] font-semibold transition-all whitespace-nowrap',
                        active
                          ? 'bg-amber-500/20 text-amber-200 shadow-sm ring-1 ring-inset ring-amber-400/35'
                          : 'text-slate-400 hover:text-slate-200'
                      )}
                    >
                      {l.label}
                    </button>
                  );
                })}
              </div>
            </div>
            <div className="h-5 w-px shrink-0 bg-slate-800" />
          </>
        )}

        <SegmentedControl
          label="Side"
          value={filters.side}
          options={SIDE_OPTIONS}
          onSelect={(side) => onChange({ side })}
          activeClass={(v) =>
            v === 'CT'
              ? 'bg-sky-500/25 text-sky-200 ring-1 ring-inset ring-sky-400/40'
              : v === 'T'
                ? 'bg-amber-500/25 text-amber-200 ring-1 ring-inset ring-amber-400/40'
                : 'bg-slate-700/90 text-white'
          }
        />

        <div className="h-5 w-px shrink-0 bg-slate-800" />

        <SegmentedControl
          label="Overlay"
          value={filters.metric}
          options={METRIC_OPTIONS}
          onSelect={(metric) => onChange({ metric })}
          activeClass={() =>
            'bg-emerald-500/20 text-emerald-200 ring-1 ring-inset ring-emerald-400/35'
          }
        />

        <div className="h-5 w-px shrink-0 bg-slate-800" />

        <SegmentedControl
          label="Rank Top 20"
          value={filters.rankBy}
          options={RANK_OPTIONS}
          onSelect={(rankBy) => onChange({ rankBy })}
        />

        <div className="h-5 w-px shrink-0 bg-slate-800" />

        {/* Weapon dropdown */}
        <div className="flex min-w-0 shrink-0 items-center gap-1.5">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Weapon
          </span>
          <Select
            value={filters.weaponClass}
            onValueChange={(v) => onChange({ weaponClass: v as WeaponClassFilter })}
          >
            <SelectTrigger className="w-[86px]">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All</SelectItem>
              <SelectItem value="rifle">Rifle</SelectItem>
              <SelectItem value="sniper">Sniper</SelectItem>
              <SelectItem value="smg">SMG</SelectItem>
              <SelectItem value="pistol">Pistol</SelectItem>
            </SelectContent>
          </Select>
        </div>

        {/* Phase dropdown */}
        <div className="flex min-w-0 shrink-0 items-center gap-1.5">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Phase
          </span>
          <Select
            value={filters.phase}
            onValueChange={(v) => onChange({ phase: v as PhaseFilter })}
          >
            <SelectTrigger className="w-[104px]">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All</SelectItem>
              <SelectItem value="pre_plant">Pre-plant</SelectItem>
              <SelectItem value="post_plant">Post-plant</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      {/* Advanced Popover */}
      <Popover>
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            size="sm"
            className={cn(
              'shrink-0 gap-1.5',
              advancedModified && 'border-emerald-500/45 text-emerald-200'
            )}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            <span>Advanced</span>
            {advancedModified && (
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            )}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="end" className="w-[330px] space-y-4">
          <div className="flex items-center justify-between border-b border-slate-800 pb-2.5">
            <div>
              <h3 className="text-xs font-semibold text-white">Hold & Overlay Tuning</h3>
              <p className="text-[10px] text-slate-400">
                Fine-tune ADAD detection and heatmap rendering
              </p>
            </div>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 gap-1 px-2 text-[10px] text-slate-400 hover:text-white"
              onClick={onResetAdvanced}
            >
              <RotateCcw className="h-3 w-3" />
              Reset
            </Button>
          </div>

          <div className="space-y-3.5">
            <SliderField
              label="ADAD Hold Radius"
              valueDisplay={`${filters.maxHoldRadius}u`}
              value={filters.maxHoldRadius}
              min={60}
              max={180}
              step={5}
              onChange={(v) => onChange({ maxHoldRadius: v })}
            />
            <SliderField
              label="Min Hold Time"
              valueDisplay={`${filters.minHoldSeconds.toFixed(1)}s`}
              value={filters.minHoldSeconds}
              min={0.5}
              max={4.0}
              step={0.1}
              onChange={(v) => onChange({ minHoldSeconds: Number(v.toFixed(1)) })}
            />
            <SliderField
              label="Smoothing (Sigma)"
              valueDisplay={`${filters.sigmaUnits}u`}
              value={filters.sigmaUnits}
              min={25}
              max={90}
              step={5}
              onChange={(v) => onChange({ sigmaUnits: v })}
            />
            <SliderField
              label="Min Duels per Dot"
              valueDisplay={`${filters.minDuels}`}
              value={filters.minDuels}
              min={2}
              max={20}
              step={1}
              onChange={(v) => onChange({ minDuels: v })}
            />
            <SliderField
              label="Overlay Opacity"
              valueDisplay={`${Math.round(filters.overlayOpacity * 100)}%`}
              value={Math.round(filters.overlayOpacity * 100)}
              min={20}
              max={100}
              step={5}
              onChange={(v) => onChange({ overlayOpacity: v / 100 })}
            />
          </div>

          <div className="space-y-2.5 border-t border-slate-800 pt-3">
            <SwitchField
              label="Exclude Flashed Kills"
              checked={filters.excludeFlashed}
              onChange={(v) => onChange({ excludeFlashed: v })}
            />
            <SwitchField
              label="Exclude Smoke Kills"
              checked={filters.excludeSmoke}
              onChange={(v) => onChange({ excludeSmoke: v })}
            />
            <SwitchField
              label="Show All Duel Lines"
              checked={filters.showAllDuelLines}
              onChange={(v) => onChange({ showAllDuelLines: v })}
            />
          </div>
        </PopoverContent>
      </Popover>
    </div>
  );
}

function SliderField({
  label,
  valueDisplay,
  value,
  min,
  max,
  step,
  onChange,
}: {
  label: string;
  valueDisplay: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (val: number) => void;
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-[11px]">
        <span className="font-medium text-slate-300">{label}</span>
        <span className="rounded bg-slate-800/90 px-1.5 py-px font-mono text-[10px] font-semibold text-emerald-300">
          {valueDisplay}
        </span>
      </div>
      <Slider
        value={[value]}
        min={min}
        max={max}
        step={step}
        onValueChange={([v]) => onChange(v)}
      />
    </div>
  );
}

function SwitchField({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (val: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-center justify-between text-[11px] font-medium text-slate-300 hover:text-white">
      <span>{label}</span>
      <Switch checked={checked} onCheckedChange={onChange} />
    </label>
  );
}
