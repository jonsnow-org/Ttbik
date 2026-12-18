import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import Tool from "@/components/en/EnNumberWords";

export const metadata = enToolMetadata("number-to-words");

export default function Page() {
  return (
    <EnToolPage slug="number-to-words">
      <Tool />
    </EnToolPage>
  );
}
