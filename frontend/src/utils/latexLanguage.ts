import type { Monaco } from "@monaco-editor/react";

let registered = false;

export function registerLatexLanguage(monaco: Monaco): void {
  if (registered) return;
  registered = true;

  monaco.languages.register({ id: "latex" });
  monaco.languages.setMonarchTokensProvider("latex", {
    tokenizer: {
      root: [
        [/%.*$/, "comment"],
        [/\\(?:begin|end)\{[^}]+\}/, "keyword"],
        [/\\(?:section|subsection|subsubsection|documentclass|usepackage|textbf|textit|href|item)\b/, "keyword"],
        [/\\[a-zA-Z@]+/, "tag"],
        [/\\./, "string.escape"],
        [/\$\$[\s\S]*?\$\$/, "number"],
        [/\$[^$]*\$/, "number"],
        [/[{}[\]]/, "delimiter.bracket"],
      ],
    },
  });

  monaco.editor.defineTheme("tailor-dark", {
    base: "vs-dark",
    inherit: true,
    rules: [
      { token: "comment", foreground: "64748b", fontStyle: "italic" },
      { token: "keyword", foreground: "34d399", fontStyle: "bold" },
      { token: "tag", foreground: "60a5fa" },
      { token: "number", foreground: "fbbf24" },
      { token: "delimiter.bracket", foreground: "c084fc" },
    ],
    colors: {
      "editor.background": "#0b1120",
      "editor.lineHighlightBackground": "#162033",
      "editorLineNumber.foreground": "#475569",
      "editorLineNumber.activeForeground": "#94a3b8",
    },
  });
}

export const STARTER_BASE_LATEX = `\\documentclass[11pt,letterpaper]{article}
\\usepackage[margin=0.6in]{geometry}
\\usepackage{enumitem}
\\usepackage[hidelinks]{hyperref}

\\pagestyle{empty}
\\setlength{\\parindent}{0pt}
\\setlist[itemize]{noitemsep, topsep=2pt, leftmargin=1.4em}

\\newcommand{\\resumeSection}[1]{%
  \\vspace{6pt}%
  {\\large\\bfseries\\uppercase{#1}}%
  \\vspace{2pt}\\hrule\\vspace{4pt}%
}

\\begin{document}

\\begin{center}
  {\\LARGE\\bfseries Jordan Taylor} \\\\[3pt]
  San Francisco, CA $\\cdot$ jordan.taylor@email.com $\\cdot$
  \\href{https://github.com/jordantaylor}{github.com/jordantaylor}
\\end{center}

\\resumeSection{Summary}
Software Engineer with 4+ years of experience building distributed backend services, cloud data pipelines, and developer tools in Python, TypeScript, and PostgreSQL.

\\resumeSection{Skills}
\\textbf{Languages:} Python, TypeScript, Go, SQL \\\\
\\textbf{Frameworks \\& Cloud:} FastAPI, React, Docker, Kubernetes, AWS, Terraform, PostgreSQL, Redis

\\resumeSection{Experience}
\\textbf{Senior Software Engineer} \\hfill \\textit{2023 -- Present} \\\\
\\textit{CloudScale Systems} \\hfill \\textit{San Francisco, CA}
\\begin{itemize}
  \\item Architected high-throughput REST APIs in Python and FastAPI serving 18M+ daily requests with p99 latency under 45ms.
  \\item Reduced AWS infrastructure spend by 28\\% by profiling container workloads and tuning Kubernetes autoscaling policies.
  \\item Built automated CI/CD checks and observability dashboards across 12 microservices, cutting incident recovery time by 40\\%.
\\end{itemize}

\\vspace{4pt}
\\textbf{Software Engineer} \\hfill \\textit{2021 -- 2023} \\\\
\\textit{DataPulse Analytics} \\hfill \\textit{Seattle, WA}
\\begin{itemize}
  \\item Developed React and TypeScript analytics workflows backed by PostgreSQL and Redis caching for enterprise customers.
  \\item Optimized SQL query plans and batch ingestion pipelines, reducing daily ETL runtime from 90 minutes to 14 minutes.
\\end{itemize}

\\resumeSection{Education}
\\textbf{B.S. in Computer Science} \\hfill \\textit{University of Washington}

\\end{document}
`;
