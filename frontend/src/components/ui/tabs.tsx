import React from "react";
import { cn } from "../../lib/utils";

export type TabItem<T extends string> = {
  id: T;
  label: string;
  badge?: string | number;
  icon?: React.ReactNode;
};

export function Tabs<T extends string>({
  items,
  active,
  onChange,
  ariaLabel,
  className,
}: {
  items: TabItem<T>[];
  active: T;
  onChange: (id: T) => void;
  ariaLabel: string;
  className?: string;
}) {
  return (
    <nav
      aria-label={ariaLabel}
      className={cn(
        "flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-slate-100/90 p-1",
        className,
      )}
    >
      {items.map((item) => {
        const selected = item.id === active;
        return (
          <button
            key={item.id}
            type="button"
            aria-pressed={selected}
            onClick={() => onChange(item.id)}
            className={cn(
              "inline-flex cursor-pointer items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
              selected
                ? "bg-white text-[#0f293a] shadow-xs ring-1 ring-slate-200"
                : "text-slate-600 hover:bg-white/60 hover:text-slate-900",
            )}
          >
            {item.icon}
            <span>{item.label}</span>
            {item.badge !== undefined && (
              <span
                className={cn(
                  "rounded-full px-1.5 py-0.5 text-[11px] font-semibold tabular",
                  selected ? "bg-[#0f293a]/10 text-[#0f293a]" : "bg-slate-200/80 text-slate-700",
                )}
              >
                {item.badge}
              </span>
            )}
          </button>
        );
      })}
    </nav>
  );
}
