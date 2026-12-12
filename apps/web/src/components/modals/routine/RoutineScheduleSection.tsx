import React from 'react'
import { Clock } from 'lucide-react'
import { SegmentedControl } from '../../common/SegmentedControl'
import { ToggleSwitch } from '../../common/ToggleSwitch'
import type { RoutineSchedulePreview } from '../../../types'
import type { PresetCadence, ScheduleTabMode } from './routinePresets'

export interface RoutineScheduleSectionProps {
  scheduleTab: ScheduleTabMode
  onSelectScheduleTab: (tab: ScheduleTabMode) => void
  enabled: boolean
  onChangeEnabled: (enabled: boolean) => void
  presetCadence: PresetCadence
  onChangePresetCadence: (cadence: PresetCadence) => void
  presetHour: string
  presetMinute: string
  onChangePresetTime: (hour: string, minute: string) => void
  onChangePresetMinute: (minute: string) => void
  presetWeekday: string
  onChangePresetWeekday: (weekday: string) => void
  presetMonthDay: string
  onChangePresetMonthDay: (monthDay: string) => void
  customCron: string
  onChangeCustomCron: (cron: string) => void
  timezone: string
  timezoneOptions: string[]
  onChangeTimezone: (tz: string) => void
  schedulePreview: RoutineSchedulePreview | null
}

const compactSelectClass =
  'w-full h-9 px-2.5 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer'

export const RoutineScheduleSection: React.FC<RoutineScheduleSectionProps> = ({
  scheduleTab,
  onSelectScheduleTab,
  enabled,
  onChangeEnabled,
  presetCadence,
  onChangePresetCadence,
  presetHour,
  presetMinute,
  onChangePresetTime,
  onChangePresetMinute,
  presetWeekday,
  onChangePresetWeekday,
  presetMonthDay,
  onChangePresetMonthDay,
  customCron,
  onChangeCustomCron,
  timezone,
  timezoneOptions,
  onChangeTimezone,
  schedulePreview,
}) => {
  const presetTimeValue = `${String(presetHour || '09').padStart(2, '0')}:${String(
    presetMinute || '00'
  ).padStart(2, '0')}`

  return (
    <div className="p-3.5 rounded-xl bg-zinc-50/70 dark:bg-zinc-800/30 border border-zinc-200 dark:border-zinc-700/80 flex flex-col gap-3">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div className="flex items-center gap-3 flex-wrap">
          <span className="text-xs font-semibold text-zinc-800 dark:text-zinc-200 inline-flex items-center gap-1.5">
            <Clock size={14} className="text-teal-500" />
            <span>Schedule</span>
          </span>
          {scheduleTab !== 'manual' && (
            <div className="inline-flex items-center gap-2 pl-2.5 border-l border-zinc-200 dark:border-zinc-700/80">
              <ToggleSwitch
                size="sm"
                checked={enabled}
                onChange={onChangeEnabled}
                ariaLabel="Schedule active"
              />
              <span className="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                {enabled ? 'Schedule active' : 'Schedule paused'}
              </span>
            </div>
          )}
        </div>
        <SegmentedControl<ScheduleTabMode>
          selectedId={scheduleTab}
          onSelect={onSelectScheduleTab}
          items={[
            { id: 'preset', label: 'Preset' },
            { id: 'cron', label: 'Custom Cron' },
            { id: 'manual', label: 'On-Demand' },
          ]}
        />
      </div>

      {scheduleTab === 'preset' && (
        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
          <div
            className={
              presetCadence === 'weekly' || presetCadence === 'monthly'
                ? 'sm:col-span-4'
                : 'sm:col-span-5'
            }
          >
            <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1">
              Frequency
            </label>
            <select
              value={presetCadence}
              onChange={(e) =>
                onChangePresetCadence(e.target.value as PresetCadence)
              }
              className={compactSelectClass}
            >
              <option value="hourly">Hourly</option>
              <option value="daily">Daily</option>
              <option value="weekdays">Weekdays (Mon–Fri)</option>
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </select>
          </div>

          {presetCadence === 'weekly' && (
            <div className="sm:col-span-3">
              <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1">
                Day
              </label>
              <select
                value={presetWeekday}
                onChange={(e) => onChangePresetWeekday(e.target.value)}
                className={compactSelectClass}
              >
                <option value="1">Monday</option>
                <option value="2">Tuesday</option>
                <option value="3">Wednesday</option>
                <option value="4">Thursday</option>
                <option value="5">Friday</option>
                <option value="6">Saturday</option>
                <option value="0">Sunday</option>
              </select>
            </div>
          )}

          {presetCadence === 'monthly' && (
            <div className="sm:col-span-2">
              <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1">
                Day (1–28)
              </label>
              <input
                type="number"
                min={1}
                max={28}
                value={presetMonthDay}
                onChange={(e) => onChangePresetMonthDay(e.target.value)}
                className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
              />
            </div>
          )}

          {presetCadence === 'hourly' ? (
            <div className="sm:col-span-3">
              <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1">
                Minute
              </label>
              <input
                type="number"
                min={0}
                max={59}
                value={presetMinute}
                onChange={(e) => onChangePresetMinute(e.target.value)}
                className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
              />
            </div>
          ) : (
            <div
              className={
                presetCadence === 'weekly'
                  ? 'sm:col-span-2'
                  : 'sm:col-span-3'
              }
            >
              <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1">
                Time
              </label>
              <input
                type="time"
                value={presetTimeValue}
                onChange={(e) => {
                  const [hh, mm] = (e.target.value || '09:00').split(':')
                  onChangePresetTime(hh || '09', mm || '00')
                }}
                className="w-full h-9 px-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm tabular-nums text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
              />
            </div>
          )}

          <div
            className={
              presetCadence === 'weekly' || presetCadence === 'monthly'
                ? 'sm:col-span-3'
                : 'sm:col-span-4'
            }
          >
            <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1">
              Timezone
            </label>
            <select
              value={timezone}
              onChange={(e) => onChangeTimezone(e.target.value)}
              className={compactSelectClass}
            >
              {timezoneOptions.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
          </div>
        </div>
      )}

      {scheduleTab === 'cron' && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div>
            <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1">
              Cron Expression
            </label>
            <input
              type="text"
              value={customCron}
              onChange={(e) => onChangeCustomCron(e.target.value)}
              placeholder="0 9 * * 1-5"
              className="w-full h-9 px-3 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-sm font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300 mb-1">
              Timezone
            </label>
            <select
              value={timezone}
              onChange={(e) => onChangeTimezone(e.target.value)}
              className={compactSelectClass}
            >
              {timezoneOptions.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
          </div>
        </div>
      )}

      {schedulePreview &&
        (schedulePreview.valid ? (
          <div className="text-xs text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5 flex-wrap">
            <span className="font-medium text-teal-700 dark:text-teal-300">
              {schedulePreview.summary}
            </span>
            {schedulePreview.next_runs_local[0] && (
              <>
                <span className="text-zinc-300 dark:text-zinc-600">·</span>
                <span className="tabular-nums">
                  Next: {schedulePreview.next_runs_local[0]}
                </span>
              </>
            )}
          </div>
        ) : (
          <div className="px-3 py-2 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-300">
            {schedulePreview.error || 'Invalid cron schedule'}
          </div>
        ))}
    </div>
  )
}

