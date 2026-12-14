import React from "react";

export interface ProcessStep {
  id: string;
  num: string;
  title: string;
  subtitle: string;
}

interface ProcessStepperProps {
  activeStep?: string;
  onStepClick?: (stepId: string) => void;
}

export const ProcessStepper: React.FC<ProcessStepperProps> = ({
  activeStep = "predict",
  onStepClick,
}) => {
  const steps: ProcessStep[] = [
    {
      id: "sense",
      num: "01",
      title: "Zone data",
      subtitle: "Sample polygons and counts",
    },
    {
      id: "predict",
      num: "02",
      title: "Risk estimate",
      subtitle: "Recent count change",
    },
    {
      id: "divert",
      num: "03",
      title: "Adjacent zone",
      subtitle: "Lowest non-critical density",
    },
    {
      id: "dispatch",
      num: "04",
      title: "Alert operators",
      subtitle: "Web demo and incident log",
    },
    {
      id: "reunite",
      num: "05",
      title: "Lost and found",
      subtitle: "Text descriptor matching",
    },
  ];
  const activeIndex = Math.max(0, steps.findIndex((step) => step.id === activeStep));
  const progress = (activeIndex / (steps.length - 1)) * 100;

  return (
    <div className="process-stepper-wrap" role="region" aria-label="Crowd Safety Pipeline">
      <div className="process-stepper-line-track">
        <div className="process-stepper-beam" style={{ width: `${progress}%` }} />
      </div>

      <div className="process-stepper-items">
        {steps.map((step) => {
          const isActive = step.id === activeStep;
          const isComplete = steps.indexOf(step) < activeIndex;
          return (
            <button
              key={step.id}
              className={`process-step-node ${isActive ? "process-step-node--active" : ""} ${isComplete ? "process-step-node--complete" : ""}`}
              aria-current={isActive ? "step" : undefined}
              onClick={() => onStepClick?.(step.id)}
              type="button"
              id={`step-${step.id}`}
            >
              <div className="process-step-badge">
                <span className="process-step-num">{step.num}</span>
                <span className="process-step-pulse" />
              </div>
              <div className="process-step-info">
                <span className="process-step-title">{step.title}</span>
                <span className="process-step-sub">{step.subtitle}</span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
};
