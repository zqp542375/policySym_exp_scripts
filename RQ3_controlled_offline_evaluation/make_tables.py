"""Generate manuscript tables from checked CSV summaries (no manual result entry)."""
import csv, argparse
from pathlib import Path
HERE=Path(__file__).resolve().parent

def tables(out):
    a={(r['split'],r['method']):r for r in csv.DictReader((HERE/'results_augmented/summary.csv').open())}
    b={(r['split'],r['method'],r['ranker']):r for r in csv.DictReader((HERE/'results_augmented/ranking_summary.csv').open())}
    def v(s,m,k):return float(a[s,m][k])
    def rate(s,m):return f"{v(s,m,'hit_pct_mean'):.1f} $\\pm$ {v(s,m,'hit_pct_sd'):.1f}"
    def length(s,m):return f"{v(s,m,'success_len_mean'):.2f}"
    out.mkdir(parents=True,exist_ok=True)
    header=r'''\begin{table}[H]\centering\footnotesize
\caption{Matched offline decision policies using the augmented-graph port and 65536 training transitions per learned policy. Values are mean recorded-path hit rates (\%) $\pm$ SD across three seeds; mean length is conditional on a hit. Each split contributes 900 episodes per row.}\label{tab:offline_policy}
\setlength{\tabcolsep}{3.5pt}
\begin{tabular}{@{}lrrrr@{}}\toprule
&\multicolumn{2}{c}{Public split}&\multicolumn{2}{c}{Grouped split}\\\cmidrule(lr){2-3}\cmidrule(l){4-5}
Policy & Hit (\%) & Length & Hit (\%) & Length\\\midrule
'''
    rows=[]
    for name,m in [('PPO','PPO-50'),('Behavior cloning','BC-50'),('Random accept','Random-50'),('Accept all','AcceptAll-50'),('Graph rule','GraphRule-50')]:
        rows.append(f'{name} & {rate("public",m)} & {length("public",m)} & {rate("group",m)} & {length("group",m)} \\\\')
    (out/'table8.tex').write_text(header+'\n'.join(rows)+r'''
\bottomrule\end{tabular}
\end{table}
''')
    header=r'''\begin{table}[H]\centering\footnotesize
\caption{Controlled PPO proposal and reward variants. Hit rates (\%) are mean $\pm$ SD over three seeds. The final columns report successful-path length and realized graph share (\%, nonforced proposals) on the grouped split. The requested graph probability $p$ applies only to non-oracle, nonforced draws.}\label{tab:offline_ablation}
\setlength{\tabcolsep}{3pt}
\begin{tabular}{@{}lrrrr@{}}\toprule
Variant & Public hit & Grouped hit & Length & Graph\\\midrule
'''
    configs=[('Graph $p=0$','PPO-0'),('Graph $p=.25$','PPO-25'),('Graph $p=.50$','PPO-50'),('Graph $p=.75$','PPO-75'),('Graph $p=1$','PPO-100'),('No length penalty','PPO-no-length'),('No oracle proposals','PPO-no-oracle-proposal'),('Graph only$^{a}$','PPO-graph-only'),('Random only$^{a}$','PPO-random-only'),('No forced target','PPO-no-force')]
    rows=[f'{n} & {rate("public",m)} & {rate("group",m)} & {length("group",m)} & {v("group",m,"realized_graph_pct_mean"):.1f} \\\\' for n,m in configs]
    (out/'table9.tex').write_text(header+'\n'.join(rows[:5])+'\n\\midrule\n'+'\n'.join(rows[5:])+r'''
\bottomrule\end{tabular}
\par\smallskip\parbox{.98\linewidth}{\scriptsize $^{a}$ Training excludes oracle-derived proposals; graph only terminates at a missing graph successor, whereas random only uses all represented functions. Both retain the final-position target rule.}
\end{table}
''')
    header=r'''\begin{table}[H]\centering\footnotesize
\caption{Ranking on identical candidate pools from controlled PPO ($p=.5$, augmented graph). Top-two hit (\%) is the fraction of target/seed batches retaining at least one recorded path (mean $\pm$ SD across seeds); selected-path hit (\%) is the pooled fraction of retained paths in the oracle. There are 45 batches per split.}\label{tab:offline_ranking}
\setlength{\tabcolsep}{3pt}
\begin{tabular}{@{}lrrrr@{}}\toprule
&\multicolumn{2}{c}{Public split}&\multicolumn{2}{c}{Grouped split}\\\cmidrule(lr){2-3}\cmidrule(l){4-5}
Ranking & Top-two & Path hit & Top-two & Path hit\\\midrule
'''
    rows=[]
    for name,ranker in [('First seen','first'),('Frequency','frequency'),('Shortest first','shortest'),('Bigram score','language'),('Released-style','released-style'),('With refinement','refined')]:
        vs=[]
        for split in ('public','group'):
            r=b[split,'PPO-50',ranker];vs.extend([f"{float(r['top2_pct_mean']):.1f} $\\pm$ {float(r['top2_pct_sd']):.1f}",f"{100*int(r['hits'])/int(r['selected']):.1f}"])
        rows.append(name+' & '+' & '.join(vs)+r' \\')
    (out/'table10.tex').write_text(header+'\n'.join(rows)+r'''
\bottomrule\end{tabular}
\end{table}
''')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('out',type=Path);a=p.parse_args();tables(a.out)
