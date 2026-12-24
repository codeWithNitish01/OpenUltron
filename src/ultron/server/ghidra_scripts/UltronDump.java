// Run by Ghidra's headless analyzer for Ultron's reverse-engineering tool.
// Reads the analysed program and writes plain text to the file given as argument 1.
// Argument 2 (optional): a function name; then its decompiled C is written instead of
// the overview. Nothing here runs the program being analysed.
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.data.StringDataInstance;
import ghidra.program.model.listing.Data;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.program.model.symbol.Symbol;
import java.io.File;
import java.io.PrintWriter;

public class UltronDump extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] a = getScriptArgs();
        String want = a.length > 1 ? a[1].toLowerCase() : "";
        try (PrintWriter w = new PrintWriter(new File(a[0]), "UTF-8")) {
            if (want.isEmpty()) {
                overview(w);
            } else {
                decompile(w, want);
            }
        }
    }

    private void overview(PrintWriter w) {
        w.println("program: " + currentProgram.getName());
        w.println("format: " + currentProgram.getExecutableFormat());
        w.println("language: " + currentProgram.getLanguageID());
        w.println("image base: " + currentProgram.getImageBase());
        w.println("functions: " + currentProgram.getFunctionManager().getFunctionCount());
        w.println("\n== imports (external functions) ==");
        int n = 0;
        for (Symbol s : currentProgram.getSymbolTable().getExternalSymbols()) {
            if (n++ >= 200) break;
            w.println(s.getParentNamespace().getName() + "::" + s.getName());
        }
        w.println("\n== functions (first 150) ==");
        n = 0;
        FunctionIterator it = currentProgram.getFunctionManager().getFunctions(true);
        while (it.hasNext() && n++ < 150) {
            Function f = it.next();
            w.println(f.getEntryPoint() + "  " + f.getName() + "  " + f.getSignature());
        }
        w.println("\n== strings (first 150) ==");
        n = 0;
        for (Data d : currentProgram.getListing().getDefinedData(true)) {
            if (n >= 150) break;
            StringDataInstance s = StringDataInstance.getStringDataInstance(d);
            if (s != StringDataInstance.NULL_INSTANCE && s.getStringValue() != null
                    && s.getStringValue().length() >= 6) {
                n++;
                w.println(d.getAddress() + "  " + s.getStringValue());
            }
        }
    }

    private void decompile(PrintWriter w, String want) throws Exception {
        DecompInterface di = new DecompInterface();
        di.openProgram(currentProgram);
        int found = 0;
        FunctionIterator it = currentProgram.getFunctionManager().getFunctions(true);
        while (it.hasNext() && found < 3) {
            Function f = it.next();
            if (!f.getName().toLowerCase().contains(want)
                    && !f.getEntryPoint().toString().equalsIgnoreCase(want)) continue;
            found++;
            DecompileResults r = di.decompileFunction(f, 60, monitor);
            w.println("// " + f.getEntryPoint() + "  " + f.getName());
            w.println(r.decompileCompleted() ? r.getDecompiledFunction().getC()
                    : "// decompiler failed: " + r.getErrorMessage());
        }
        if (found == 0) w.println("No function matches " + want);
        di.dispose();
    }
}
