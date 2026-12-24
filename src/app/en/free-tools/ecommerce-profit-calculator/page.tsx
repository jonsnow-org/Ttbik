import EnToolPage, { enToolMetadata } from "@/components/en/EnToolPage";
import Tool from "@/components/en/EnStoreProfit";

export const metadata = enToolMetadata("ecommerce-profit-calculator");

export default function Page() {
  return (
    <EnToolPage slug="ecommerce-profit-calculator">
      <Tool />
    </EnToolPage>
  );
}
