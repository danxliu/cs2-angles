import * as React from 'react';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '@/lib/utils';

const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px] font-semibold tracking-wide transition-colors whitespace-nowrap',
  {
    variants: {
      variant: {
        default: 'border-slate-700/70 bg-slate-800/80 text-slate-200',
        emerald: 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300',
        rose: 'border-rose-500/35 bg-rose-500/15 text-rose-300',
        amber: 'border-amber-500/35 bg-amber-500/15 text-amber-300',
        sky: 'border-sky-500/35 bg-sky-500/15 text-sky-300',
        violet: 'border-violet-500/35 bg-violet-500/15 text-violet-300',
        outline: 'border-slate-700/70 bg-transparent text-slate-300',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
