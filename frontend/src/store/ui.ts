import { create } from "zustand";

interface UiStore {
  addOpen: boolean;
  addSymbol: string;
  openAdd: (symbol?: string) => void;
  closeAdd: () => void;
}

export const useUi = create<UiStore>((set) => ({
  addOpen: false,
  addSymbol: "",
  openAdd: (symbol) => set({ addOpen: true, addSymbol: symbol ?? "" }),
  closeAdd: () => set({ addOpen: false, addSymbol: "" }),
}));
