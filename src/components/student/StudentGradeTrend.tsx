import { useId } from "react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useTranslation } from "react-i18next";
import { intlLocale } from "@/lib/locale";

export interface TrendPoint { date: string; score: number }

/** Notes ramenées sur 20, de la plus ancienne à la plus récente. */
export const StudentGradeTrend = ({ points }: { points: TrendPoint[] }) => {
  const { t } = useTranslation();
  const gradient = useId();
  const axis = { fontSize: 12, tickLine: false, axisLine: false, tick: { fill: "hsl(var(--muted-foreground))" } };
  const decimal = new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 });

  return (
    <div className="h-60">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: -24 }}>
          <defs>
            <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="hsl(var(--accent))" stopOpacity={0.2} />
              <stop offset="100%" stopColor="hsl(var(--accent))" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
          <XAxis dataKey="date" {...axis} />
          <YAxis domain={[0, 20]} ticks={[0, 5, 10, 15, 20]} {...axis} />
          <Tooltip
            contentStyle={{ backgroundColor: "hsl(var(--background))", borderColor: "hsl(var(--border))", borderRadius: 12, fontSize: 12 }}
            formatter={(value: number) => [`${decimal.format(value)} / 20`, t("studentPortal.recent.grade")]}
          />
          <Area type="linear" dataKey="score" stroke="hsl(var(--accent))" strokeWidth={2} fill={`url(#${gradient})`} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
};
