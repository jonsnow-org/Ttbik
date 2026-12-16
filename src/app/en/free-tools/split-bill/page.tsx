import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import Tool from "@/components/en/EnSplitBill";

export const metadata = enToolMetadata("split-bill");

export default function Page() {
  return (
    <EnToolPage slug="split-bill">
      <Tool />
    </EnToolPage>
  );
}
