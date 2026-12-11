import { createContext, useContext } from "react";
import { findingAnchor, jumpTo } from "./ui";

/**
 * How a link to a finding (a map arc, a takeaway, a matrix row) opens it.
 * Inside the analysis workspace it switches to the finding's section and
 * selects it; anywhere else it falls back to scrolling to the finding.
 */
export const OpenFinding = createContext<(findingId: string) => void>((id) => jumpTo(findingAnchor(id)));

export const useOpenFinding = () => useContext(OpenFinding);
