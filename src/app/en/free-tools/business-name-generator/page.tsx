import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import EnAiTool from "@/components/en/EnAiTool";

export const metadata = enToolMetadata("business-name-generator");

export default function Page() {
  return (
    <EnToolPage slug="business-name-generator">
      <EnAiTool api="/api/free-tools/business-name" field="description" max={200} placeholder="Describe your business, e.g. a specialty coffee shop for students" button="Generate names" />
    </EnToolPage>
  );
}
