import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import Tool from "@/components/en/EnZakat";

export const metadata = enToolMetadata("zakat-calculator");

export default function Page() {
  return (
    <EnToolPage slug="zakat-calculator">
      <Tool />
    </EnToolPage>
  );
}
