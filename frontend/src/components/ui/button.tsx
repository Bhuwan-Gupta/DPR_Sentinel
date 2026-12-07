import React from "react";
import { cn } from "../../lib/utils";

export type ButtonVariant = "default" | "primary" | "secondary" | "outline" | "ghost" | "destructive";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

const variantClasses: Record<ButtonVariant, string> = {
  default: "border-slate-300 bg-white text-slate-900 hover:bg-slate-100",
  primary: "border-[#0f293a] bg-[#0f293a] text-white hover:bg-[#173b52]",
  secondary: "border-slate-200 bg-slate-100 text-slate-900 hover:bg-slate-200",
  outline: "border-slate-300 bg-transparent text-slate-800 hover:bg-slate-100",
  ghost: "border-transparent bg-transparent text-slate-700 hover:bg-slate-100",
  destructive: "border-rose-700 bg-rose-700 text-white hover:bg-rose-800",
};

const sizeClasses: Record<ButtonSize, string> = {
  sm: "px-2.5 py-1.5 text-xs",
  md: "px-3 py-2 text-sm",
  lg: "px-4 py-2.5 text-sm",
};

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "default", size = "md", ...props }, ref) => (
    <button
      ref={ref}
      className={cn(
        "inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-md border font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#144d63] disabled:cursor-not-allowed disabled:opacity-50 aria-pressed:border-[#0f293a] aria-pressed:bg-slate-100 aria-pressed:text-slate-950",
        variantClasses[variant],
        sizeClasses[size],
        className,
      )}
      {...props}
    />
  ),
);
Button.displayName = "Button";
