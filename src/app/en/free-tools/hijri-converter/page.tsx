import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import Tool from "@/components/en/EnHijri";

export const metadata = enToolMetadata("hijri-converter");

export default function Page() {
  return (
    <EnToolPage slug="hijri-converter">
      <Tool />
    </EnToolPage>
  );
}
