import React from "react";
import { cn } from "../../lib/utils";

export type AlertVariant = "info" | "warning" | "error" | "success";

const alertStyles: Record<AlertVariant, string> = {
  info: "border-sky-200 bg-sky-50 text-sky-900",
  warning: "border-amber-300 bg-amber-50 text-amber-950",
  error: "border-rose-300 bg-rose-50 text-rose-900",
  success: "border-emerald-200 bg-emerald-50 text-emerald-950",
};

export interface AlertProps extends React.HTMLAttributes<HTMLDivElement> {
  variant?: AlertVariant;
}

export function Alert({ className, variant = "info", ...props }: AlertProps) {
  return (
    <div
      className={cn("rounded-md border px-3.5 py-2.5 text-sm", alertStyles[variant], className)}
      {...props}
    />
  );
}

export function Separator({ className, ...props }: React.HTMLAttributes<HTMLHRElement>) {
  return <hr className={cn("border-t border-slate-200", className)} {...props} />;
}
