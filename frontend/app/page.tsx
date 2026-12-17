import Link from "next/link";

import { LandingDemo } from "@/components/landing-demo";

const STEPS = [
  { title: "Upload", body: "Add your PDFs. They're stored privately, and scanned pages are read with OCR." },
  { title: "Read", body: "ResearchMind finds the abstract, methods, results and limitations, and keeps every page number." },
  { title: "Search", body: "Your question is matched by keywords and by meaning, so the right passages surface first." },
  { title: "Answer", body: "The answer is written only from those passages, with a citation for every statement." },
  { title: "Check", body: "Each claim is tested against the source: quotes, numbers and statistics must match." },
];

type Mark = "yes" | "limited" | "no";

const TOOLS = ["ResearchMind", "AI chatbots", "Paper search engines", "Reference managers"] as const;

const ROWS: { feature: string; marks: [Mark, Mark, Mark, Mark] }[] = [
  { feature: "Answers questions about your own papers", marks: ["yes", "limited", "no", "no"] },
  { feature: "Cites the exact paper and page", marks: ["yes", "limited", "limited", "no"] },
  { feature: "Checks quotes, numbers and p-values", marks: ["yes", "no", "no", "no"] },
  { feature: "Flags when a paper contradicts itself", marks: ["yes", "no", "no", "no"] },
  { feature: "Tells you when the evidence is missing", marks: ["yes", "limited", "limited", "no"] },
  { feature: "Separates new ideas from published findings", marks: ["yes", "no", "no", "no"] },
  { feature: "Discovers new literature", marks: ["yes", "limited", "yes", "limited"] },
  { feature: "Organizes papers and notes by project", marks: ["yes", "limited", "limited", "yes"] },
];

const FEATURES = [
  { title: "Ask across a project", body: "Ask one question or several at once. Each one gets its own evidence." },
  { title: "Compare papers", body: "See methods, data, findings and limitations side by side, including where papers disagree." },
  { title: "Find open questions", body: "Spot possible gaps in the papers you've collected, clearly scoped to your library." },
  { title: "Draft hypotheses", body: "Get testable ideas, each linked to the finding or limitation that inspired it." },
  { title: "Plan experiments", body: "Turn verified evidence into an experiment plan and a referenced report." },
  { title: "Discover papers", body: "Search open scholarly catalogues and import papers straight into a project." },
];

function MarkCell({ mark, highlight }: { mark: Mark; highlight: boolean }) {
  const label = { yes: "Yes", limited: "Limited", no: "No" }[mark];
  const style = {
    yes: highlight ? "bg-moss text-white" : "bg-emerald-50 text-emerald-800",
    limited: "bg-amber-50 text-amber-800",
    no: "bg-slate-100 text-slate-500",
  }[mark];
  return <span className={`inline-flex w-[4.5rem] justify-center rounded-full py-1 text-xs font-semibold ${style}`}>{label}</span>;
}

function Eyebrow({ children }: { children: React.ReactNode }) {
  return <p className="text-sm font-semibold uppercase tracking-[0.12em] text-moss">{children}</p>;
}

export default function HomePage() {
  return (
    <main className="min-h-screen bg-paper text-ink">
      <header className="sticky top-0 z-20 border-b border-line/70 bg-paper/85 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
          <Link href="/" className="flex items-center gap-2.5 font-display text-lg font-bold">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-ink text-sm font-bold text-white">R</span>
            ResearchMind
          </Link>
          <nav className="hidden items-center gap-8 text-sm font-medium text-slate-600 md:flex">
            <a href="#how" className="transition hover:text-ink">How it works</a>
            <a href="#compare" className="transition hover:text-ink">Why ResearchMind</a>
            <a href="#features" className="transition hover:text-ink">Features</a>
          </nav>
          <div className="flex items-center gap-1 text-sm font-semibold">
            <Link href="/login" className="hidden whitespace-nowrap rounded-lg px-3 py-2 text-slate-700 transition hover:text-ink sm:inline-block">Sign in</Link>
            <Link href="/register" className="whitespace-nowrap rounded-lg bg-ink px-4 py-2 text-white transition hover:bg-moss">Get started</Link>
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="relative overflow-hidden">
        <div aria-hidden className="pointer-events-none absolute -right-48 -top-48 h-[36rem] w-[36rem] rounded-full bg-moss/10 blur-3xl" />
        <div className="relative mx-auto grid max-w-6xl items-center gap-16 px-6 pb-24 pt-16 lg:grid-cols-[1.08fr_1fr] lg:pt-24">
          <div className="animate-fade-up">
            <p className="inline-flex items-center gap-2 rounded-full border border-line bg-white px-3.5 py-1.5 text-xs font-semibold text-moss shadow-sm">
              <span className="h-1.5 w-1.5 rounded-full bg-moss" />
              AI research assistant for academic papers
            </p>
            <h1 className="mt-6 text-[2.5rem] font-bold leading-[1.1] sm:text-5xl xl:text-[3.25rem]">
              Ask your papers.
              <span className="block text-moss lg:whitespace-nowrap">Verify every answer.</span>
            </h1>
            <p className="mt-6 max-w-lg text-lg leading-relaxed text-slate-600">
              Upload your research PDFs and ask questions in plain language. Every answer cites the exact paper and
              page, and every claim is checked against the source before you see it.
            </p>
            <div className="mt-9 flex flex-wrap gap-3">
              <Link href="/register" className="rounded-xl bg-ink px-6 py-3.5 font-semibold text-white shadow-card transition hover:-translate-y-0.5 hover:bg-moss">
                Start for free
              </Link>
              <a href="#how" className="rounded-xl border border-line bg-white px-6 py-3.5 font-semibold transition hover:border-moss/50">
                See how it works
              </a>
            </div>
            <dl className="mt-12 grid max-w-lg grid-cols-3 gap-6 border-t border-line pt-6">
              {[
                ["Page-level", "citations for every claim"],
                ["Checked", "claims in every answer"],
                ["Private", "visible only to you"],
              ].map(([value, label]) => (
                <div key={value}>
                  <dt className="font-display text-lg font-bold">{value}</dt>
                  <dd className="mt-1 text-sm leading-snug text-slate-500">{label}</dd>
                </div>
              ))}
            </dl>
          </div>
          <div className="animate-fade-up [animation-delay:120ms]">
            <LandingDemo />
            <p className="mt-4 text-center text-sm text-slate-500">
              A live example from a published, open-access study. Click a claim to see how it was checked.
            </p>
          </div>
        </div>
      </section>

      {/* How it works */}
      <section id="how" className="scroll-mt-16 border-y border-line bg-white py-24">
        <div className="mx-auto max-w-6xl px-6">
          <Eyebrow>How it works</Eyebrow>
          <h2 className="mt-3 max-w-2xl text-4xl font-bold leading-tight">From a PDF to an answer you can trust</h2>
          <p className="mt-4 max-w-2xl text-lg text-slate-600">Five steps run automatically every time you upload a paper or ask a question.</p>
          <ol className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {STEPS.map((step, index) => (
              <li key={step.title} className="rounded-2xl border border-line bg-paper/60 p-6 transition hover:-translate-y-1 hover:border-moss/40 hover:bg-white hover:shadow-lift">
                <span className="flex h-8 w-8 items-center justify-center rounded-full bg-moss/10 text-sm font-bold text-moss">{index + 1}</span>
                <h3 className="mt-4 text-lg font-bold">{step.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-slate-600">{step.body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Comparison */}
      <section id="compare" className="scroll-mt-16 py-24">
        <div className="mx-auto max-w-6xl px-6">
          <Eyebrow>Why ResearchMind</Eyebrow>
          <h2 className="mt-3 max-w-2xl text-4xl font-bold leading-tight">Why not just use a chatbot?</h2>
          <p className="mt-4 max-w-2xl text-lg text-slate-600">
            General AI tools write well, but they rarely show where an answer came from or whether it is accurate.
            ResearchMind is built around the evidence.
          </p>
          <div className="mt-10 overflow-x-auto rounded-2xl border border-line bg-white shadow-card">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead>
                <tr className="border-b border-line">
                  <th scope="col" className="px-6 py-4 font-medium text-slate-500">What you get</th>
                  {TOOLS.map((tool, index) => (
                    <th key={tool} scope="col" className={`px-4 py-4 text-center font-semibold ${index === 0 ? "bg-moss/[0.07] text-moss" : ""}`}>
                      {tool}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ROWS.map((row) => (
                  <tr key={row.feature} className="border-b border-line transition-colors last:border-0 hover:bg-paper/70">
                    <th scope="row" className="px-6 py-4 font-medium">{row.feature}</th>
                    {row.marks.map((mark, index) => (
                      <td key={TOOLS[index]} className={`px-4 py-4 text-center ${index === 0 ? "bg-moss/[0.07]" : ""}`}>
                        <MarkCell mark={mark} highlight={index === 0} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-4 max-w-3xl text-sm leading-relaxed text-slate-500">
            &ldquo;Limited&rdquo; means only some tools in that group offer it, or offer it in part. This is a general
            comparison by type of tool, not a review of specific products. ResearchMind&apos;s checks are automated:
            they catch many errors, but they don&apos;t replace reading the paper.
          </p>
        </div>
      </section>

      {/* Features */}
      <section id="features" className="scroll-mt-16 border-t border-line bg-white py-24">
        <div className="mx-auto max-w-6xl px-6">
          <Eyebrow>Features</Eyebrow>
          <h2 className="mt-3 max-w-2xl text-4xl font-bold leading-tight">Everything your literature review needs</h2>
          <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map((feature) => (
              <div key={feature.title} className="rounded-2xl border border-line p-6 transition hover:-translate-y-0.5 hover:border-moss/40 hover:shadow-card">
                <h3 className="text-lg font-bold">{feature.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-slate-600">{feature.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Call to action */}
      <section className="px-6 py-24">
        <div className="relative mx-auto max-w-4xl overflow-hidden rounded-3xl bg-ink px-8 py-16 text-center text-white sm:px-16">
          <div aria-hidden className="pointer-events-none absolute -right-20 -top-20 h-64 w-64 rounded-full bg-moss/50 blur-3xl" />
          <h2 className="relative text-3xl font-bold leading-tight sm:text-4xl">Spend less time checking.<span className="block text-emerald-300">More time thinking.</span></h2>
          <p className="relative mx-auto mt-4 max-w-lg text-lg text-white/70">
            Create a free workspace, upload a paper and ask your first question.
          </p>
          <div className="relative mt-9 flex flex-wrap justify-center gap-3">
            <Link href="/register" className="rounded-xl bg-white px-6 py-3.5 font-semibold text-ink transition hover:-translate-y-0.5 hover:bg-emerald-50">
              Start for free
            </Link>
            <Link href="/login" className="rounded-xl border border-white/25 px-6 py-3.5 font-semibold transition hover:bg-white/10">
              Sign in
            </Link>
          </div>
        </div>
      </section>

      <footer className="border-t border-line py-8">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 text-sm text-slate-500">
          <span className="font-display font-bold text-ink">ResearchMind</span>
          <span>Answers grounded in your own papers.</span>
        </div>
      </footer>
    </main>
  );
}
