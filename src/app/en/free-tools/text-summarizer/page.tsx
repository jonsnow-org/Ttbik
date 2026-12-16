import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import EnAiTool from "@/components/en/EnAiTool";

export const metadata = enToolMetadata("text-summarizer");

export default function Page() {
  return (
    <EnToolPage slug="text-summarizer">
      <EnAiTool api="/api/free-tools/text-analyzer" max={2500} modes={[["summarize", "Summarize"], ["reviews", "Analyze reviews"]]} placeholder="Paste the text, or several customer reviews one per line" button="Analyze" />
    </EnToolPage>
  );
}
