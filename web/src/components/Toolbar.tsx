'use client';

import { ArrowCounterClockwise, SlidersHorizontal } from '@phosphor-icons/react';
import { IS_STATIC } from '@/lib/base-path';
import {
  DEFAULT_FILTERS,
  type FilterState,
  type MapLayer,
  type MetricType,
  type PhaseFilter,
  type SideFilter,
  type WeaponClassFilter,
  type XMarkerMode,
} from '@/types/api';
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
import { Separator } from '@/components/ui/separator';
import { Slider } from '@/components/ui/slider';
import { Switch } from '@/components/ui/switch';

interface ToolbarProps {
  filters: FilterState;
  onChange: (patch: Partial<FilterState>) => void;
  onResetSettings: () => void;
  layers: MapLayer[];
  xMode: XMarkerMode;
  onChangeXMode: (mode: XMarkerMode) => void;
}

const OVERLAY_OPTIONS: { value: MetricType; label: string }[] = [
  { value: 'win_rate', label: 'Win %' },
  { value: 'kda', label: 'KDA' },
  { value: 'held', label: 'Most Held' },
];

const SIDE_OPTIONS: { value: SideFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'CT', label: 'CT' },
  { value: 'T', label: 'T' },
];

const X_MODE_OPTIONS: { value: XMarkerMode; label: string }[] = [
  { value: 'eliminated', label: 'Eliminated' },
  { value: 'winner', label: 'Winner' },
];

function SegmentedGroup<T extends string>({
  label,
  value,
  options,
  onSelect,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onSelect: (val: T) => void;
}) {
  return (
    <div className="flex shrink-0 items-center gap-2">
      <span className="text-[11px] font-medium text-zinc-400">{label}</span>
      <div className="inline-flex h-7 items-center rounded-md border border-zinc-800 bg-zinc-950 p-0.5">
        {options.map((opt) => {
          const active = opt.value === value;
          return (
            <button
              key={opt.value}
              type="button"
              onClick={() => onSelect(opt.value)}
              className={cn(
                'rounded-sm px-2.5 py-0.5 text-xs font-medium transition-colors whitespace-nowrap cursor-pointer',
                active
                  ? 'bg-zinc-800 text-zinc-50'
                  : 'text-zinc-400 hover:text-zinc-200'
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

export function Toolbar({
  filters,
  onChange,
  onResetSettings,
  layers,
  xMode,
  onChangeXMode,
}: ToolbarProps) {
  const showLayerToggle = layers.length > 1;
  const settingsModified =
    filters.weaponClass !== DEFAULT_FILTERS.weaponClass ||
    filters.phase !== DEFAULT_FILTERS.phase ||
    filters.maxHoldRadius !== DEFAULT_FILTERS.maxHoldRadius ||
    filters.minHoldSeconds !== DEFAULT_FILTERS.minHoldSeconds ||
    filters.sigmaUnits !== DEFAULT_FILTERS.sigmaUnits ||
    filters.minDuels !== DEFAULT_FILTERS.minDuels ||
    Math.abs(filters.overlayOpacity - DEFAULT_FILTERS.overlayOpacity) > 0.01 ||
    filters.excludeFlashed !== DEFAULT_FILTERS.excludeFlashed ||
    filters.excludeSmoke !== DEFAULT_FILTERS.excludeSmoke ||
    filters.showAllDuelLines !== DEFAULT_FILTERS.showAllDuelLines ||
    xMode !== 'eliminated';

  return (
    <div className="flex min-h-10 shrink-0 items-center justify-between gap-3 border-b border-zinc-800 bg-[#111113] px-4 py-1.5">
      <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">
        <SegmentedGroup
          label="Overlay"
          value={filters.metric}
          options={OVERLAY_OPTIONS}
          onSelect={(metric) => onChange({ metric })}
        />

        <Separator orientation="vertical" className="h-4" />

        <SegmentedGroup
          label="Side"
          value={filters.side}
          options={SIDE_OPTIONS}
          onSelect={(side) => onChange({ side })}
        />

        {showLayerToggle && (
          <>
            <Separator orientation="vertical" className="h-4" />
            <SegmentedGroup
              label="Layer"
              value={filters.layer}
              options={layers.map((l) => ({ value: l.id, label: l.label }))}
              onSelect={(layer) => onChange({ layer })}
            />
          </>
        )}
      </div>

      {/* Settings Popover */}
      <Popover>
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            size="sm"
            className="shrink-0 gap-1.5 text-zinc-200"
          >
            <SlidersHorizontal className="h-3.5 w-3.5 text-zinc-400" />
            <span>Settings</span>
            {settingsModified && (
              <span className="h-1.5 w-1.5 rounded-sm bg-zinc-200" />
            )}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="end" className="w-[340px] space-y-4">
          <div className="flex items-center justify-between border-b border-zinc-800 pb-2.5">
            <span className="text-xs font-semibold text-zinc-100">
              Filters & Display
            </span>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 gap-1 px-2 text-[11px] text-zinc-400 hover:text-zinc-100"
              onClick={onResetSettings}
            >
              <ArrowCounterClockwise className="h-3 w-3" />
              Reset
            </Button>
          </div>

          {/* Weapon Class & Phase */}
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="block text-[11px] font-medium text-zinc-400">
                Weapon Class
              </label>
              <Select
                value={filters.weaponClass}
                onValueChange={(v) =>
                  onChange({ weaponClass: v as WeaponClassFilter })
                }
              >
                <SelectTrigger>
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

            <div className="space-y-1.5">
              <label className="block text-[11px] font-medium text-zinc-400">
                Phase
              </label>
              <Select
                value={filters.phase}
                onValueChange={(v) => onChange({ phase: v as PhaseFilter })}
              >
                <SelectTrigger>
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

          <Separator />

          {/* Sliders */}
          <div className="space-y-3">
            {!IS_STATIC && (
              <>
                <SliderField
                  label="ADAD Hold Radius"
                  valueDisplay={`${filters.maxHoldRadius}u`}
                  value={filters.maxHoldRadius}
                  min={30}
                  max={140}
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
                  onChange={(v) =>
                    onChange({ minHoldSeconds: Number(v.toFixed(1)) })
                  }
                />
                <SliderField
                  label="Smoothing"
                  valueDisplay={`${filters.sigmaUnits}u`}
                  value={filters.sigmaUnits}
                  min={25}
                  max={90}
                  step={5}
                  onChange={(v) => onChange({ sigmaUnits: v })}
                />
                <SliderField
                  label="Min Duels"
                  valueDisplay={`${filters.minDuels}`}
                  value={filters.minDuels}
                  min={2}
                  max={20}
                  step={1}
                  onChange={(v) => onChange({ minDuels: v })}
                />
              </>
            )}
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

          <Separator />

          {/* Toggles */}
          <div className="space-y-2.5">
            <SwitchField
              label="Exclude Flashed"
              checked={filters.excludeFlashed}
              onChange={(v) => onChange({ excludeFlashed: v })}
            />
            <SwitchField
              label="Exclude Smoke"
              checked={filters.excludeSmoke}
              onChange={(v) => onChange({ excludeSmoke: v })}
            />
            <SwitchField
              label="Show All Duel Lines"
              checked={filters.showAllDuelLines}
              onChange={(v) => onChange({ showAllDuelLines: v })}
            />
          </div>

          <Separator />

          {/* X Marker Mode */}
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-zinc-300">
              X Marker Mode
            </span>
            <div className="inline-flex h-7 items-center rounded-md border border-zinc-800 bg-zinc-950 p-0.5">
              {X_MODE_OPTIONS.map((opt) => {
                const active = opt.value === xMode;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => onChangeXMode(opt.value)}
                    className={cn(
                      'rounded-sm px-2 py-0.5 text-[11px] font-medium transition-colors cursor-pointer',
                      active
                        ? 'bg-zinc-800 text-zinc-50'
                        : 'text-zinc-400 hover:text-zinc-200'
                    )}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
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
      <div className="flex items-center justify-between text-xs">
        <span className="text-zinc-300">{label}</span>
        <span className="font-medium text-zinc-200 tabular-nums">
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
    <label className="flex cursor-pointer items-center justify-between text-xs text-zinc-300 hover:text-zinc-100">
      <span>{label}</span>
      <Switch checked={checked} onCheckedChange={onChange} />
    </label>
  );
}
