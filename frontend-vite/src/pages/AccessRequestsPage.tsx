import { useSearchParams } from "react-router-dom";
import { AccessRequestCenterView } from "../components/access/AccessRequestCenterView";

export function AccessRequestsPage() {
  const [searchParams] = useSearchParams();
  const requestId = searchParams.get("requestId");

  return <AccessRequestCenterView initialSelectedRequestId={requestId} />;
}
