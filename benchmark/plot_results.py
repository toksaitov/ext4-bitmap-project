#!/usr/bin/env python3
"""
plot_results.py: analyze trace-cmd block allocation data and generate plots.

Parses trace-cmd report output from both stock and sabotaged kernels,
computes per-allocation latency from timestamp deltas, and produces:
  * <prefix>_latency.csv: summary statistics table
  * <prefix>_cdf.png: CDF plot

Usage:
    python3 plot_results.py <stock_trace.txt> <sabotaged_trace.txt> <output_dir> [prefix]

The optional prefix (default: "alloc") is prepended to the output filenames.
"""

import sys
import os
import re
import math


def parse_trace(path):
    events = []
    pattern = re.compile(
        r'\s+[\w/.:=-]+-\d+\s+\[\d+\]\s+'
        r'(\d+\.\d+):\s+ext4_allocate_blocks:.*'
        r'len\s+(\d+)\s+block\s+(\d+)\s+'
        r'lblk\s+\d+\s+goal\s+(\d+)'
    )
    with open(path) as f:
        for line in f:
            m = pattern.search(line)
            if m:
                ts = float(m.group(1))
                length = int(m.group(2))
                block = int(m.group(3))
                goal = int(m.group(4))
                events.append((ts, goal, block, length))
    return events


def compute_latencies(events):
    latencies = []
    for i in range(1, len(events)):
        delta = (events[i][0] - events[i - 1][0]) * 1e6
        if delta > 0:
            latencies.append(delta)
    return latencies


def compute_displacements(events):
    return [abs(e[2] - e[1]) for e in events]


def percentile(sorted_values, p):
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * p / 100.0
    f = int(k)
    c = f + 1
    if c >= len(sorted_values):
        return sorted_values[f]
    return sorted_values[f] + (k - f) * (sorted_values[c] - sorted_values[f])


def mean(values):
    return sum(values) / len(values) if values else 0.0


def stdev(values):
    if len(values) < 2:
        return 0.0
    m = mean(values)
    return math.sqrt(sum((x - m) ** 2 for x in values) / (len(values) - 1))


def main():
    if len(sys.argv) < 4:
        print(f"Usage: {sys.argv[0]} <stock_trace.txt> <sabotaged_trace.txt> "
              f"<output_dir> [prefix]", file=sys.stderr)
        sys.exit(1)

    stock_path = sys.argv[1]
    sabotaged_path = sys.argv[2]
    output_dir = sys.argv[3]
    prefix = sys.argv[4] if len(sys.argv) > 4 else 'alloc'

    os.makedirs(output_dir, exist_ok=True)

    stock_events = parse_trace(stock_path)
    sabotaged_events = parse_trace(sabotaged_path)

    if not stock_events or not sabotaged_events:
        print("Error: no allocation events found in one or both trace files.",
              file=sys.stderr)
        sys.exit(1)

    stock_lat = sorted(compute_latencies(stock_events))
    sab_lat = sorted(compute_latencies(sabotaged_events))

    stock_disp = compute_displacements(stock_events)
    sab_disp = compute_displacements(sabotaged_events)

    csv_path = os.path.join(output_dir, f'{prefix}_latency.csv')
    with open(csv_path, 'w') as f:
        f.write('metric,stock,sabotaged,ratio\n')
        metrics = [
            ('alloc_count', len(stock_events), len(sabotaged_events)),
            ('mean_us', mean(stock_lat), mean(sab_lat)),
            ('median_us', percentile(stock_lat, 50),
             percentile(sab_lat, 50)),
            ('p90_us', percentile(stock_lat, 90),
             percentile(sab_lat, 90)),
            ('p99_us', percentile(stock_lat, 99),
             percentile(sab_lat, 99)),
            ('max_us', max(stock_lat) if stock_lat else 0,
             max(sab_lat) if sab_lat else 0),
            ('displacement_mean', mean(stock_disp), mean(sab_disp)),
        ]
        for name, sv, sabv in metrics:
            ratio = sabv / sv if sv > 0 else float('inf')
            f.write(f'{name},{sv:.2f},{sabv:.2f},{ratio:.2f}\n')

    print(f"Summary written to {csv_path}")

    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(10, 6))

        p99_max = max(percentile(stock_lat, 99),
                      percentile(sab_lat, 99))
        nice = [10, 20, 50, 100, 200, 500]
        x_max = next((n for n in nice if n >= p99_max), 500)

        y_stock = [(i + 1) / len(stock_lat) for i in range(len(stock_lat))]
        ax.plot(stock_lat, y_stock, 'b-',
                label='Stock (bitmap)', linewidth=2)

        y_sab = [(i + 1) / len(sab_lat) for i in range(len(sab_lat))]
        ax.plot(sab_lat, y_sab, 'r-',
                label='Sabotaged (extent list)', linewidth=2)

        ax.set_xscale('log')
        ax.set_xlim(1, x_max)
        ax.set_xlabel('Allocation Latency (\u03bcs)')
        ax.set_ylabel('Cumulative Fraction')
        ax.set_title('Allocation Latency CDF: Stock vs Sabotaged Kernel')

        for level, label in [(0.5, 'P50'), (0.9, 'P90')]:
            ax.axhline(y=level, color='grey', linestyle=':', linewidth=0.8,
                        alpha=0.5)
            ax.text(x_max * 0.85, level + 0.015, label,
                    fontsize=8, color='grey', ha='right')

        s_p50 = percentile(stock_lat, 50)
        s_p90 = percentile(stock_lat, 90)
        b_p50 = percentile(sab_lat, 50)
        b_p90 = percentile(sab_lat, 90)

        ax.axvline(x=s_p50, color='blue', linestyle='--',
                    linewidth=1, alpha=0.6)
        ax.axvline(x=b_p50, color='red', linestyle='--',
                    linewidth=1, alpha=0.6)
        ax.text(s_p50, 0.46, f' {s_p50:.0f}\u03bcs', color='blue',
                ha='left', fontsize=9, fontweight='bold')
        ax.text(b_p50, 0.46, f' {b_p50:.0f}\u03bcs', color='red',
                ha='left', fontsize=9, fontweight='bold')

        r_p50 = b_p50 / s_p50 if s_p50 > 0 else float('inf')
        r_p90 = b_p90 / s_p90 if s_p90 > 0 else float('inf')
        stock_cov = sum(1 for x in stock_lat if x <= x_max) / len(stock_lat)
        sab_cov = sum(1 for x in sab_lat if x <= x_max) / len(sab_lat)
        info = (f'P50 ratio: {r_p50:.1f}x\n'
                f'P90 ratio: {r_p90:.1f}x\n'
                f'Shown: {stock_cov:.0%} / {sab_cov:.0%}')
        ax.text(0.97, 0.42, info, transform=ax.transAxes, fontsize=9,
                ha='right', va='top',
                bbox=dict(boxstyle='round', facecolor='lightyellow',
                          alpha=0.85))

        ax.legend(loc='upper left')
        ax.grid(True, which='major', alpha=0.3)
        ax.grid(True, which='minor', alpha=0.1)
        ax.set_ylim(0, 1.08)

        plt.tight_layout()
        png_path = os.path.join(output_dir, f'{prefix}_cdf.png')
        plt.savefig(png_path, dpi=150)
        print(f"Plot written to {png_path}")

    except ImportError:
        print("Warning: matplotlib not available, skipping plot generation",
              file=sys.stderr)


if __name__ == '__main__':
    main()
