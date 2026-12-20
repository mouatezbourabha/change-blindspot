"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRepository } from "@/components/repository";
import { Failure, Loading, Panel } from "@/components/states";
import { Button } from "@/components/ui/button";
import { useAction } from "@/hooks/use-api";
import { request, type Scenario, type Settings, type SimulationReport } from "@/lib/api";
import { t } from "@/lib/i18n";

/** The change shown below. A test of the API checks that it gives the result shown below. */
const EXAMPLE: Scenario = {
  kind: "signature",
  target: "shop/prices.py#final_price",
  signature: "(price: float, country: str) -> float",
};

function Outcome({ name, file, children, tone }: { name: string; file: string; children: React.ReactNode; tone: string }) {
  return (
    <li className="py-2.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <span className="code">{name}</span>
        <span className="code text-quiet">{file}</span>
      </div>
      <p className={`text-sm ${tone}`}>{children}</p>
    </li>
  );
}

function Example() {
  const router = useRouter();
  const { reload } = useRepository();
  const { start, busy, error } = useAction(async () => {
    await request<Settings>("/example", "POST");
    return request<SimulationReport>("/simulate", "POST", EXAMPLE);
  });
  const run = async () => {
    const report = await start();
    if (!report) return;
    reload();
    router.push(`/simulator/?id=${report.analysis_id}`);
  };
  return (
    <section>
      <h2>{t("An example")}</h2>
      <p className="mt-1 max-w-[68ch]">
        {t("A small shop computes its prices with one function. You want it to ask for the country too, because taxes differ.")}
      </p>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Panel title={t("The change you have in mind")}>
          <p className="code text-quiet">shop/prices.py</p>
          <pre className="code mt-2 overflow-x-auto leading-6">
            <span className="text-breaks">- def final_price(price: float) -&gt; float:</span>
            {"\n"}
            <span className="text-covered">+ def final_price(price: float, country: str) -&gt; float:</span>
          </pre>
        </Panel>
        <Panel title={t("What the tool answers")}>
          <ul className="divide-y divide-line">
            <Outcome name="cart_total" file="shop/cart.py" tone="text-breaks">{t("Breaks: it does not give the country.")}</Outcome>
            <Outcome name="invoice_line" file="shop/invoice.py" tone="text-breaks">{t("Breaks too, and no test would have told you.")}</Outcome>
            <Outcome name="checkout" file="shop/checkout.py" tone="text-quiet">{t("Affected: it uses cart_total.")}</Outcome>
          </ul>
        </Panel>
      </div>
      <Button className="mt-4" onClick={() => void run()} disabled={busy}>
        {busy ? t("Running the example…") : t("Run this example for real")}
      </Button>
      <p className="mt-2 max-w-[68ch] text-sm text-quiet">
        {t("It opens a tiny project that comes with the tool. To go back to yours, click the name of the project at the top of the menu.")}
      </p>
      {busy && <Loading label={t("Analysing the example")} />}
      {error && <Failure error={error} className="mt-3" />}
    </section>
  );
}

function OwnProject() {
  const { settings } = useRepository();
  return (
    <section>
      <h2>{t("With your project")}</h2>
      <ol className="mt-2 max-w-[68ch] list-decimal space-y-3 pl-5 marker:text-quiet">
        <li>
          <p className="font-medium">{t("Open its folder")}</p>
          <p className="text-quiet">{t("Click the folder at the top of the menu and paste the path. The first analysis can take a minute, the next ones are fast.")}</p>
        </li>
        <li>
          <p className="font-medium">{t("Choose a function and what you want to do to it")}</p>
          <p className="text-quiet">{t("In the simulator: delete it, rename it, or change what it takes and returns. Nothing is written in your files.")}</p>
        </li>
        <li>
          <p className="font-medium">{t("Read the list, then make the change")}</p>
          <p className="text-quiet">{t("Fix the places that break, and run the tests that the report gives you.")}</p>
        </li>
      </ol>
      {settings?.repository && (
        <Button asChild variant="outline" className="mt-4">
          <Link href="/simulator/">{t("Open the simulator")}</Link>
        </Button>
      )}
    </section>
  );
}

function Questions() {
  const rows = [
    { question: t("Can I delete or rename this function?"), page: t("Simulator"), href: "/simulator/" },
    { question: t("I already changed some code. What does it touch?"), page: t("Impact"), href: "/impact/" },
    { question: t("Who uses this function?"), page: t("Explorer"), href: "/explorer/" },
    { question: t("Which parts of my project are fragile?"), page: t("Overview"), href: "/" },
    { question: t("What did I find last time?"), page: t("History"), href: "/history/" },
  ];
  return (
    <section>
      <h2>{t("Which page answers what")}</h2>
      <ul className="mt-2 divide-y divide-line">
        {rows.map((r) => (
          <li key={r.href} className="flex items-baseline justify-between gap-6 py-2.5">
            <span>{r.question}</span>
            <Link href={r.href} className="shrink-0 underline underline-offset-4 hover:text-origin">{r.page}</Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Words() {
  const words = [
    { word: t("Breaks"), meaning: t("This place would stop working. A type checker found it, with the file and the line."), tone: "text-breaks" },
    { word: t("Affected"), meaning: t("It still works on paper, but it depends on what changes. Its result may differ."), tone: "" },
    { word: t("Potentially"), meaning: t("A link is possible but not certain, so check it yourself."), tone: "" },
    { word: t("Unknown"), meaning: t("The tool cannot tell which code is called. It says so instead of guessing."), tone: "" },
    { word: t("Risk"), meaning: t("A score out of 100 to know what to look at first. It is not the probability of a bug."), tone: "" },
  ];
  return (
    <section>
      <h2>{t("The words of a report")}</h2>
      <dl className="mt-2 divide-y divide-line">
        {words.map((w) => (
          <div key={w.word} className="grid gap-x-6 py-2.5 sm:grid-cols-[112px_minmax(0,1fr)]">
            <dt className={`font-medium ${w.tone}`}>{w.word}</dt>
            <dd className="text-quiet">{w.meaning}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export default function GuidePage() {
  return (
    <div className="max-w-[1080px]">
      <h1>{t("Know what a change breaks, before you make it")}</h1>
      <p className="mt-2 max-w-[68ch]">
        {t("In a program, functions use each other. Change one, and another can stop working in a file you did not think about. Change Blindspot finds these places first.")}
      </p>
      <p className="mt-1 max-w-[68ch] text-quiet">
        {t("It reads Python, TypeScript and JavaScript projects on your computer. It never runs your code and never changes it. Nothing is sent anywhere, unless you ask Claude for an explanation.")}
      </p>
      <div className="mt-9 space-y-10">
        <Example />
        <OwnProject />
        <div className="grid gap-x-12 gap-y-10 lg:grid-cols-2">
          <Questions />
          <Words />
        </div>
      </div>
    </div>
  );
}
