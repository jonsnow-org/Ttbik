import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import EnAiTool from "@/components/en/EnAiTool";

export const metadata = enToolMetadata("ai-writer");

export default function Page() {
  return (
    <EnToolPage slug="ai-writer">
      <EnAiTool api="/api/free-tools/writing-assistant" modes={[["caption", "Social captions"], ["blog", "Blog post"], ["product-desc", "Product description"], ["translate", "Translate"]]} placeholder="Your topic, product or the text to translate" button="Write it" />
    </EnToolPage>
  );
}
