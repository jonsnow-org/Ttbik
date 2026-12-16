import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import Tool from "@/components/en/EnJson";

export const metadata = enToolMetadata("json-formatter");

export default function Page() {
  return (
    <EnToolPage slug="json-formatter">
      <Tool />
    </EnToolPage>
  );
}
