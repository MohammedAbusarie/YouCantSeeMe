import React from 'react';
import { AlertTriangle, CheckCircle2, ShieldAlert, ShieldCheck, XCircle } from 'lucide-react';
import { AdversarialSuite, LeakMatrixData } from '../lib/api';

interface LeakMatrixProps {
  isStrongPreset: boolean;
  adversarialSuite: AdversarialSuite | null;
  leakMatrix: LeakMatrixData | null | undefined;
}

export const LeakMatrix: React.FC<LeakMatrixProps> = ({
  isStrongPreset,
  adversarialSuite,
  leakMatrix,
}) => {
  const suiteEntries = adversarialSuite ? Object.values(adversarialSuite.results || {}) : [];

  return (
    <div className="space-y-5">
      {/* Strong Preset Verdict Banner — ONLY shows "Strong" badge when isStrongPreset === true */}
      <div
        className={`rounded-xl border p-4 shadow-sm ${
          isStrongPreset
            ? 'border-emerald-200 bg-emerald-50/70'
            : 'border-rose-200 bg-rose-50/70'
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            {isStrongPreset ? (
              <div className="rounded-lg bg-emerald-100 p-2 text-emerald-700">
                <ShieldCheck className="h-5 w-5" />
              </div>
            ) : (
              <div className="rounded-lg bg-rose-100 p-2 text-rose-700">
                <ShieldAlert className="h-5 w-5" />
              </div>
            )}
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-semibold text-slate-900">
                  Adversarial Cleaner Resistance Verdict
                </h3>
                {isStrongPreset ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-white shadow-sm">
                    <CheckCircle2 className="h-3 w-3" /> Strong
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-white">
                    <XCircle className="h-3 w-3" /> Below Strong Threshold
                  </span>
                )}
              </div>
              <p className="mt-0.5 text-xs text-slate-600">
                A configuration earns the <strong>Strong</strong> badge only when every required
                cleaner route recovers <strong>&lt; 20%</strong> of original words and chained
                cleaners stay within +10pp amplification.
              </p>
            </div>
          </div>

          {adversarialSuite && (
            <div className="text-right">
              <div className="text-[11px] text-slate-500">Worst Cleaner Recovery</div>
              <div
                className={`font-mono text-lg font-bold ${
                  adversarialSuite.max_evaluated_recovery < 0.2
                    ? 'text-emerald-700'
                    : 'text-rose-700'
                }`}
              >
                {(adversarialSuite.max_evaluated_recovery * 100).toFixed(1)}%
              </div>
            </div>
          )}
        </div>

        {!isStrongPreset &&
          adversarialSuite?.failure_reasons &&
          adversarialSuite.failure_reasons.length > 0 && (
            <div className="mt-3 space-y-1 border-t border-rose-200/70 pt-2.5">
              {adversarialSuite.failure_reasons.map((reason, idx) => (
                <div key={idx} className="flex items-start gap-1.5 text-xs text-rose-800">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
                  <span>{reason}</span>
                </div>
              ))}
            </div>
          )}
      </div>

      {/* Heatmap Matrix: Adversarial Cleaners x Layer Combinations */}
      {leakMatrix && leakMatrix.rows && leakMatrix.rows.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h4 className="text-sm font-semibold text-slate-900">
                Leak Matrix — Cleaners × Layer Combinations (Word Recovery %)
              </h4>
              <p className="text-xs text-slate-500">
                Lower recovery % means stronger protection. Green &lt; 20% (Strong pass), Red ≥
                20% (Leaked).
              </p>
            </div>
            <div className="flex items-center gap-3 text-[11px]">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-3 w-3 rounded bg-emerald-100 ring-1 ring-emerald-400" />
                &lt; 20% Protected
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-3 w-3 rounded bg-rose-100 ring-1 ring-rose-400" />
                ≥ 20% Leaked
              </span>
            </div>
          </div>

          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-[11px] text-slate-600">
                <tr>
                  <th className="sticky left-0 z-10 bg-slate-50 px-3 py-2.5 font-semibold">
                    Adversarial Cleaner / Route
                  </th>
                  {leakMatrix.layers.map((layer) => (
                    <th
                      key={layer}
                      className="whitespace-nowrap px-3 py-2.5 text-center font-mono font-semibold"
                    >
                      {layer}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {leakMatrix.rows.map((row) => (
                  <tr key={row.cleaner_id} className="hover:bg-slate-50/70">
                    <td className="sticky left-0 z-10 bg-white px-3 py-2 font-medium text-slate-800">
                      <div className="flex items-center gap-2">
                        {row.route && (
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-600">
                            {row.route}
                          </span>
                        )}
                        <span className="truncate">{row.name}</span>
                      </div>
                    </td>
                    {leakMatrix.layers.map((layer) => {
                      const val = row.recovery_pct?.[layer];
                      const num = typeof val === 'number' ? val : 0;
                      const safe = num < 20;
                      return (
                        <td key={layer} className="px-2 py-1.5 text-center">
                          <span
                            className={`inline-block min-w-[54px] rounded-md px-2 py-1 font-mono text-[11px] font-semibold ${
                              safe
                                ? 'bg-emerald-100 text-emerald-800 ring-1 ring-emerald-300/70'
                                : 'bg-rose-100 text-rose-800 ring-1 ring-rose-300/70'
                            }`}
                          >
                            {num.toFixed(1)}%
                          </span>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
              {leakMatrix.layer_summary && (
                <tfoot className="border-t-2 border-slate-200 bg-slate-50">
                  <tr>
                    <td className="sticky left-0 z-10 bg-slate-50 px-3 py-2.5 text-xs font-semibold text-slate-700">
                      Layer Combo Verdict
                    </td>
                    {leakMatrix.layers.map((layer) => {
                      const sum = leakMatrix.layer_summary[layer];
                      const strong = Boolean(sum?.strong_preset_passed);
                      return (
                        <td key={layer} className="px-2 py-2 text-center">
                          {strong ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-2 py-0.5 text-[10px] font-bold text-white">
                              Strong
                            </span>
                          ) : (
                            <span className="inline-flex items-center rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-700">
                              Max {sum?.max_recovery_pct?.toFixed(0) ?? '—'}%
                            </span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
        </div>
      )}

      {/* Individual Cleaner Suite Breakdown (Routes 1-13 + Chains) */}
      {suiteEntries.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h4 className="mb-3 text-sm font-semibold text-slate-900">
            Active Configuration — Adversarial Cleaner Suite (Routes 1–13 & Chains)
          </h4>
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-[11px] text-slate-600">
                <tr>
                  <th className="px-3 py-2 font-semibold">Route</th>
                  <th className="px-3 py-2 font-semibold">Cleaner</th>
                  <th className="px-3 py-2 font-semibold">Status</th>
                  <th className="px-3 py-2 text-right font-semibold">Word Recovery</th>
                  <th className="px-3 py-2 font-semibold">Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {suiteEntries.map((entry) => {
                  const pct =
                    entry.word_recovery_rate !== null && entry.word_recovery_rate !== undefined
                      ? entry.word_recovery_rate * 100
                      : null;
                  const pass = pct !== null && pct < 20;
                  return (
                    <tr key={entry.cleaner_id} className="bg-white">
                      <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px] font-semibold text-slate-600">
                        {entry.route || '—'}
                      </td>
                      <td className="px-3 py-2 font-medium text-slate-800">{entry.name}</td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            entry.status === 'ok'
                              ? 'bg-slate-100 text-slate-700'
                              : 'bg-amber-100 text-amber-800'
                          }`}
                        >
                          {entry.status}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-right">
                        {pct !== null ? (
                          <span
                            className={`inline-block min-w-[54px] rounded px-2 py-0.5 text-center font-mono text-[11px] font-semibold ${
                              pass
                                ? 'bg-emerald-100 text-emerald-800'
                                : 'bg-rose-100 text-rose-800'
                            }`}
                          >
                            {pct.toFixed(1)}%
                          </span>
                        ) : (
                          <span className="text-slate-400">N/A</span>
                        )}
                      </td>
                      <td className="max-w-xs truncate px-3 py-2 text-[11px] text-slate-500">
                        {entry.notes || '—'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
